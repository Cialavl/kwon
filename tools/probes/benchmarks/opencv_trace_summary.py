"""Audit every frozen site against the new reference, with an explicit build-only denominator."""
import csv
from collections import defaultdict
from opencv_built import *
from opencv_build_scope import scope
from opencv_built_score import grade,OK,paired_versions
from cpp_build_activity import disabled_lines

def csvrows(name):
    with (HOME/name).open(encoding='utf-8-sig',newline='') as stream:
        yield from csv.DictReader(stream)

def line_map(prefix):
    state=defaultdict(list)
    for r in csvrows(prefix+'-lines.csv'):
        rows=state[r['path']]
        if len(rows)+1!=int(r['first']):raise ValueError(r)
        rows.extend([r['state']]*(int(r['last'])-len(rows)))
    return state

def validate_contexts(data,fid,name,n,kw,ref,issues):
    group=ref['group']
    if not n:return 'empty'
    if group=='outside':
        if not kw['outside']:issues['untracked'].append(name)
        return 'outside'
    src=ref.get('owner') or name
    if kw['owner']!=ref.get('owner'):issues['wrong_entry'].append(name)
    rows=data.execute("""select target,skipped,views from observations join units on unit=id
                         left join instances using(unit,file) where file=? and msvc and src=?""",(fid,src)).fetchall()
    valid=[]
    for target,raw,views in rows:
        if group=='header' and kw['target']!=target:continue
        if views:valid.extend(disabled_lines(r) for r in json.loads(views))
        elif raw:valid.append(disabled_lines(json.loads(raw)))
    if not valid:issues['missing_context'].append(name)
    elif kw['variants']:
        if sorted(sorted(v) for v in valid)!=sorted(v for _,v in kw['variants']):issues['variants'].append(name)
    elif not kw['verified']:
        if any(valid):issues['not_verified'].append(name)
        return 'not_verified'
    elif set.intersection(*valid)!=set(kw['excluded']) or set.union(*valid)-set.intersection(*valid)!=set(kw['varying']):
        issues['skipped_ranges'].append(name)
    if group=='header':
        if kw['contexts']!=data.execute('select count(*) from observations where msvc and file=?',(fid,)).fetchone()[0]:
            issues['wrong_count'].append(name)
    return 'checked'

def audit(k,r,prefix,old,headers=None):
    db=connect()
    versions=paired_versions(db,k,r)
    if versions and headers:
        raise ValueError('Use a complete versioned Kwon run without a separate header refresh')
    data=scope()
    for label in (k,r,old):coverage(db,label)
    files={i:(name,n,length) for i,name,n,length in db.execute('select id,path,n,lines from files order by path')}
    own={Path(name) for name,n,length in files.values()}
    output=headers or k
    meta={label:{fid:json.loads(m) for fid,m in db.execute('select file,meta from runs where label=?',(label,))} for label in {k,r,output}}
    if headers:
        expected={fid for fid,m in meta[r].items() if m['group']=='header'}
        if set(meta[headers])!=expected:raise ValueError('Header refresh incomplete')
        if db.execute('select count(*) from results where label=?',(headers,)).fetchone()[0]!=sum(files[i][1] for i in expected):
            raise ValueError('Incomplete position set')
        if db.execute('select digest from passes where label=?',(headers,)).fetchone()!=(fingerprint('kwon'),):
            raise ValueError('Stale header results')
    states=line_map(prefix)
    reviewed={(row['path'],int(row['line']),int(row['col']),row['reference'],row['actual']):row['audit'] for row in csvrows(k+'-verified.csv')}
    sets={(row['path'],int(row['line']),int(row['col'])):row for row in csvrows(output+'-sets.csv')}
    evidence=Counter()
    checks=Counter()
    issues=defaultdict(list)
    counts=defaultdict(Counter)
    actual=defaultdict(Counter)
    strict_delta=defaultdict(Counter)
    status=defaultdict(Counter)
    results=defaultdict(Counter)
    group_sizes=Counter()
    query="""select s.line,s.col,s.word,s.role,v.state,v.targets,q.state,q.targets,q.meta,b.state,b.targets,b.meta
             from sites s cross join results v on v.label=? and v.site=s.id
             cross join results q on q.label=? and q.site=s.id
             cross join results b on b.label=? and b.site=s.id where s.file=? order by s.id"""
    def out(path):
        return (HOME/(output+'-'+path+'.csv')).open('w',encoding='utf-8-sig',newline='')
    with out('pending') as remaining,out('regressions') as reg,out('owners') as owners:
        pending,regress,entries=map(csv.writer,(remaining,reg,owners))
        fields=('path','line','col','word','role','build','context','owner','status','review','reference','actual','note','previous','old_target')
        pending.writerow(fields)
        regress.writerow(fields)
        entries.writerow(('path','sites','group','entry','count','target','visits','checked','reference_errors','batch'))
        for i,(name,n,size) in files.items():
            batch=headers if headers and i in meta[headers] else k
            kw,ref=meta[batch][i],meta[r][i]
            group=ref['group']
            group_sizes[group]+=1
            category=validate_contexts(data,i,name,n,kw,ref,issues)
            checks[category]+=1
            if kw['visits']>1:checks['repeated']+=1
            if kw['contexts']>1:checks['several_owners']+=1
            entries.writerow((name,n,group,kw['owner'],kw['contexts'],kw['target'],kw['visits'],category,ref['errors'],batch))
            code=states[name]
            if len(code)!=size:raise ValueError((name,size,len(code)))
            masked=set(kw['excluded'])
            if kw['variants']:masked=set.intersection(*(set(x) for _,x in kw['variants']))
            seen=0
            for l,c,w,role,ev,dst,st,hits,extra,bst,bhits,bextra in db.execute(query,(r,batch,old,i)):
                seen+=1
                flag=code[l-1]
                status[flag][st]+=1
                if flag=='disabled' and st!='missing':checks['disabled_has_hit']+=1
                if l-1 in masked:
                    checks['excluded_here']+=1
                    if st!='missing':checks['excluded_has_hit']+=1
                if group=='outside':continue
                evidence[ev]+=1
                if ev!='ref' or not dst:continue
                expected=json.loads(dst)
                target=Path(expected[0][0])
                if target not in own:
                    checks['external_ref']+=1
                    continue
                value=grade(expected,st,hits,extra)
                before=grade(expected,bst,bhits,bextra)
                review=reviewed.get((name,l,c,dst,hits),'')
                answer='verified' if value=='different' and review.startswith('same_') else value
                if value=='candidate' and (name,l,c) in sets:
                    item=sets[name,l,c]
                    if item['first']!=dst or item['actual']!=hits:raise ValueError('Stale candidate review')
                    review=item['review']
                    if review=='complete_set':answer='complete_set'
                change='kept' if before in OK and value in OK else 'fixed' if value in OK else 'regressed' if before in OK else 'other'
                for key in ('project',group,'cross' if Path(name)!=target else 'local',flag,
                            'repeated' if kw['visits']>1 else 'normal',ref['profile']+'_'+('cross' if Path(name)!=target else 'local')):
                    counts[key][value]+=1
                    actual[key][answer]+=1
                    strict_delta[key][change]+=1
                pending_site=answer not in OK and answer not in ('verified','complete_set')
                if pending_site or change=='regressed':
                    rec=(name,l,c,w,role,flag,ref['profile'],kw['owner'],answer,review,dst,hits,extra,before,bhits)
                    if pending_site:pending.writerow(rec)
                    if change=='regressed':regress.writerow(rec)
            if n!=seen:raise ValueError((name,n,seen))
    for key,tally in actual.items():
        total=sum(tally.values())
        strict=sum(counts[key][s] for s in OK)
        confirmed=strict+tally['verified']
        adjudicated=confirmed+tally['complete_set']
        results[key]=dict(total=total,strict=strict,confirmed=confirmed,adjudicated=adjudicated,
                          strict_pct=round(strict*100/total,6),confirmed_pct=round(confirmed*100/total,6),
                          adjudicated_pct=round(adjudicated*100/total,6),breakdown=tally)
    total=sum(map(lambda c:sum(c.values()),status.values()))
    if total!=sum(v[1] for v in files.values()):raise ValueError('Position count changed')
    for key in ('project','cross','header','direct','repeated'):print(key,results[key])
    print(checks,dict(issues),strict_delta['project'])
    summary=dict(kwon=k,versions=versions,header_refresh=headers,reference=r,previous=old,files=group_sizes,sites=total,checks=checks,
                 context_issues=issues,states=status,reference_within_build=evidence,score=results,raw_delta=strict_delta)
    (HOME/(output+'-audit.json')).write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--kwon',default='kwon092final')
    cli.add_argument('--headers')
    cli.add_argument('--oracle',default='llvm092')
    cli.add_argument('--previous',default='kwon1')
    cli.add_argument('--prefix',default='activity092final')
    a=cli.parse_args()
    audit(a.kwon,a.oracle,a.prefix,a.previous,a.headers)
