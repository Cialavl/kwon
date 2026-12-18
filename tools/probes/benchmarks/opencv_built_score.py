"""Score full runs only. Read historical/empty results after resolution has finished."""
from opencv_built import *
from collections import Counter,defaultdict
import csv
OK={'exact','same_file','same_usr'}

def grade(expected,state,raw,extra):
    if state=='error':return 'error'
    if not raw:return 'missing'
    if state=='self':return 'self'
    hits=json.loads(raw)
    if len(hits)!=1:
        return 'candidate' if any(t in expected for t in hits) else 'different'
    h=hits[0]
    if h in expected:
        value='exact' if h==expected[0] else 'same_usr'
    elif any(h[1:]==e[1:] and Path(h[0])==Path(e[0]) and
             os.path.samefile(SRC/h[0],SRC/e[0]) for e in expected):
        value='same_file'
    else:return 'different'
    if extra and '"condition"' in extra:return 'conditional'
    return value

def paired_versions(db,k,r):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='kwon_versions'").fetchone():
        return None
    rows = {label:(json.loads(raw),state) for label,raw,state in db.execute(
        "SELECT label,version,state FROM kwon_versions WHERE label IN (?,?)",(k,r))}
    if not rows:
        return None
    if k==r or set(rows)!={k,r}:
        raise ValueError('Need two complete versioned runs, one per engine')
    for label,engine in [(k,'kwon'),(r,'llvm')]:
        stamp,state=rows[label]
        if (state!='complete' or stamp['suite']!='opencv-f12' or stamp['data']['scope']!='all'
                or stamp['program']['engine']!=engine):
            raise ValueError('Wrong engine, scope or incomplete measurement: '+label)
    run_version.comparable(rows[k][0],rows[r][0])
    return {'kwon':rows[k][0],'oracle':rows[r][0]}

def compare(k,r):
    db=connect()
    versions=paired_versions(db,k,r)
    for key in (k,r):coverage(db,key)
    db.execute("ATTACH DATABASE ? AS old",((EMPTY/'source.sqlite3').as_uri()+'?mode=ro',))
    if db.execute("select digest from old.snapshot").fetchone()!=(SNAP,):raise ValueError('Old snapshot mismatch')
    files={i:name for i,name in db.execute('select id,path from files')}
    own={Path(name) for name in files.values()}
    meta={e:{i:json.loads(m) for i,m in db.execute('select file,meta from runs where label=?',(e,))} for e in (k,r)}
    totals=Counter()
    for i,m in meta[r].items():
        totals['llvm_'+m['profile']]+=1
        totals['llvm_no_errors']+=not m['errors']
        totals['llvm_clean_'+m['profile']]+=not m['errors']
        engine=meta[k][i]
        totals['kwon_database']+=engine['database']
        totals['kwon_errors']+=engine['errors']
        totals['kwon_ast_files']+=bool(engine['diagnostics_end'])
        totals['kwon_ast_diagnostics']+=engine['diagnostics_end']
        totals['direct_db_missing']+=m['profile']=='direct' and not engine['database']
    data=defaultdict(Counter)
    empty=defaultdict(Counter)
    previous=defaultdict(Counter)
    delta=defaultdict(Counter)
    states=Counter()
    evidence=Counter()
    filtered=defaultdict(Counter)
    file_counts=defaultdict(Counter)
    problem=Counter()
    cohort=Counter()
    q="""SELECT s.file,s.line,s.col,s.word,s.role,r.state,r.targets,k.state,k.targets,k.meta,
                base.state,base.targets,base.info,h.targets,h.old
        FROM sites s CROSS JOIN results r ON r.label=? and r.site=s.id
        CROSS JOIN results k ON k.label=? AND k.site=s.id
        LEFT JOIN old.results base ON base.pass='clean9' AND base.site=s.id
        LEFT JOIN old.historical h ON h.site=s.id AND h.evidence='ref' ORDER BY s.id"""
    def pair(name,a,b):
        data[name][b]+=1
        if a is None:return
        empty[name][a]+=1
        change='kept' if a in OK and b in OK else 'fixed' if b in OK else 'regressed' if a in OK else 'other'
        delta[name][change]+=1
    with (HOME/(k+'-issues.csv')).open('w',encoding='utf-8-sig',newline='') as out, \
         (HOME/(k+'-historical.csv')).open('w',encoding='utf-8-sig',newline='') as old:
        write=csv.writer(out)
        write.writerow(('path','line','col','word','role','context','evidence','reference','actual','status','empty','extra'))
        hist=csv.writer(old)
        hist.writerow(('path','line','col','word','original','old_target','before','after','actual','scope','evidence'))
        for i,l,c,w,role,ev,targets,st,hits,extra,bstate,bhits,binfo,hraw,origin in db.execute(q,(r,k)):
            name=files[i]
            states[st]+=1
            evidence[ev]+=1
            context=meta[r][i]['profile']
            if hraw:
                expected=json.loads(hraw)
                before=grade(expected,bstate,bhits,binfo)
                after=grade(expected,st,hits,extra)
                pair('historical',before,after)
                pair('original_'+origin,before,after)
                hist.writerow([name,l,c,w,origin,hraw,before,after,hits,context,ev])
            if ev not in ('ref','partial','error_line','recovery') or not targets:continue
            targets_list=json.loads(targets)
            ref=targets_list[0][0]
            dst=Path(ref)
            if dst not in own:
                group='generated' if ref.startswith('@build/') else 'external' if dst.is_absolute() else 'out_of_scope'
                filtered[ev][group]+=1
                continue
            scope='local' if Path(name)==dst else 'cross'
            now=grade(targets_list,st,hits,extra)
            before=grade(targets_list,bstate,bhits,binfo) if bstate else None
            for cat in (ev,ev+'_'+context,ev+'_'+scope,ev+'_'+role):
                pair(cat,before,now)
            if ev=='ref':
                file_counts[i][now]+=1
                pair(ev+'_'+context+'_'+scope,before,now)
            if ev in ('ref','partial') and now not in OK:
                problem[ev,scope,now,w]+=1
                write.writerow([name,l,c,w,role,context,ev,targets,hits,now,before,extra])
    with (HOME/(k+'-files.csv')).open('w',encoding='utf-8-sig',newline='') as out:
        write=csv.writer(out)
        write.writerow(('source','profile','database','llvm_errors','kwon_diagnostics','request_errors','ref','matched','missing','different','first_errors'))
        for i,name in files.items():
            a,b=meta[r][i],meta[k][i]
            vals=file_counts[i]
            write.writerow((name,a['profile'],b['database'],a['errors'],b['diagnostics_end'],b['errors'],sum(vals.values()),
                            sum(vals[t] for t in OK),vals['missing'],vals['different'],pack(a['examples'])))
    with (HOME/(k+'-groups.csv')).open('w',encoding='utf-8-sig',newline='') as out:
        write=csv.writer(out)
        write.writerow(('evidence','scope','status','word','count'))
        for item,n in problem.most_common():write.writerow([*item,n])
    if sum(states.values())!=db.execute('select sum(n) from files').fetchone()[0]:raise ValueError('Missing results')
    def summary(values):
        out={}
        for key,x in values.items():
            hits=sum(x[t] for t in OK)
            total=sum(x.values())
            out[key]={'total':total,'matched':hits,'rate':round(100*hits/total,5) if total else None,**x}
        return out
    result=dict(kwon=k,oracle=r,versions=versions,files=len(files),positions=sum(states.values()),counts=totals,queries=states,
                reference=evidence,excluded=filtered,configured=summary(data),empty=summary(empty),delta=delta)
    (HOME/(k+'-summary.json')).write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding='utf-8')
    print('Counts:',totals)
    for key in ('ref','ref_cross','ref_direct','partial','historical','original_missing'):
        if key in data:print(key,result['configured'][key],delta[key])
    print('Integrity:',db.execute('pragma main.quick_check').fetchone())

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--kwon',default='kwon1')
    p.add_argument('--oracle',default='llvm1')
    a=p.parse_args()
    compare(a.kwon,a.oracle)
