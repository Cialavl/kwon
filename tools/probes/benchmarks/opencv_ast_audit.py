"""Reconcile every editor tree and F12 change with the two recorded 0.9.2 passes."""
from opencv_built import *
from opencv_built_score import OK,grade,paired_versions
from collections import defaultdict
import csv

def audit(label,oracle,previous,previous_headers):
    db=connect()
    versions=paired_versions(db,label,oracle)
    for tag in (label,oracle,previous):coverage(db,tag)
    if db.execute('select build from identity').fetchone()!=(seal(),):raise ValueError('Snapshot changed')
    if db.execute('select digest from passes where label=?',(label,)).fetchone()!=(fingerprint('kwon'),):
        raise ValueError('Analysis source changed')
    source={i:(name,n,sha) for i,name,n,sha in db.execute('select id,path,n,sha from files')}
    own={Path(v[0]) for v in source.values()}
    groups={i:json.loads(m)['group'] for i,m in db.execute('select file,meta from runs where label=?',(oracle,))}
    headers={i for i, in db.execute('select file from runs where label=?',(previous_headers,))}
    if headers!={i for i,g in groups.items() if g=='header'}:raise ValueError('Incomplete header baseline')
    stats=defaultdict(Counter)
    parsers=defaultdict(Counter)
    notes=Counter()
    failures=[]
    old_ids=set()
    def out(suffix):
        return (HOME/(label+'-'+suffix+'.csv')).open('w',encoding='utf-8-sig',newline='')
    with out('editor') as ast,out('context') as info:
        w=csv.writer(ast)
        w.writerow(('path','sha256','group','baseline','old_editor','new_open','binding','new_editor','notes','frontend','nodes','request_errors'))
        details=csv.writer(info)
        details.writerow(('path','group','line','column','category','message'))
        for i,(name,n,digest) in source.items():
            group=groups[i]
            prior=previous_headers if i in headers else previous
            before,after=[json.loads(db.execute('select meta from runs where label=? and file=?',(tag,i)).fetchone()[0]) for tag in (prior,label)]
            old=before['diagnostics_end']
            current=after['diagnostics_end']
            if old:old_ids.add(i)
            frontend=after['frontend']
            if not after['viewer'] or after['errors'] or current or after['nodes']<1:failures.append(name)
            if frontend=='libclang' and not (after['variants'] or after['verified']):
                raise ValueError('Missing build evidence: '+name)
            if frontend.startswith('tree-sitter-') and (group!='outside' or not after['outside']):
                raise ValueError('Invalid source-only view: '+name)
            for d in after['context_notes']:
                category=d['category'] if not d['message'].lstrip().startswith('#error') else '#error'
                notes[category]+=1
                details.writerow((name,group,*d['span'][:2],category,d['message']))
            vals=dict(files=1,queries=n,old=old,old_files=int(bool(old)),initial=after['diagnostics'],
                      binding=after['binding_diagnostics'],editor=current,editor_files=int(bool(current)),
                      notes=len(after['context_notes']),note_files=int(bool(after['context_notes'])),
                      errors=after['errors'],nodes=after['nodes'],empty=int(not n))
            for agg in (stats['all'],stats[group],parsers[frontend]):agg.update(vals)
            w.writerow((name,digest,group,prior,old,after['diagnostics'],after['binding_diagnostics'],current,
                        len(after['context_notes']),frontend,after['nodes'],after['errors']))
    delta=Counter()
    grades=Counter()
    losses=[]
    with out('changes') as stream:
        w=csv.writer(stream)
        w.writerow(('path','line','col','word','evidence','reference','before','after','old_targets','new_targets','old_notes','new_notes'))
        query="""select s.line,s.col,s.word,v.state,v.targets,a.state,a.targets,a.meta,b.state,b.targets,b.meta
            from sites s cross join results a on a.label=? and a.site=s.id
            cross join results b on b.label=? and b.site=s.id
            cross join results v on v.label=? and v.site=s.id
            where s.file=? and (a.state!=b.state or a.targets is not b.targets or a.meta is not b.meta)"""
        for i,(name,n,digest) in source.items():
            prior=previous_headers if i in headers else previous
            for l,c,word,ev,dst,old,oh,oe,new,nh,ne in db.execute(query,(prior,label,oracle,i)):
                delta['changed']+=1
                if oh!=nh:delta['targets']+=1
                if oh and not nh:
                    delta['lost']+=1
                    losses.append((name,l,c))
                expected=json.loads(dst) if dst else []
                if ev=='ref' and groups[i]!='outside' and expected and Path(expected[0][0]) in own:
                    old,new=grade(expected,old,oh,oe),grade(expected,new,nh,ne)
                    grades[old+' -> '+new]+=1
                    if old in OK and new not in OK:delta['regressed']+=1
                w.writerow((name,l,c,word,ev,dst,old,new,oh,nh,oe,ne))
    summary=dict(label=label,versions=versions,oracle=oracle,previous=[previous,previous_headers],groups=stats,editor=parsers,
                 context=notes,changes=delta,project=grades,failures=failures,lost=losses)
    (HOME/(label+'-diagnostics.json')).write_text(json.dumps(summary,indent=2,ensure_ascii=False),encoding='utf8')
    print(stats['all'],notes,delta,grades)
    if failures or losses or delta['regressed']:raise ValueError((failures,losses[:8],delta))
    if stats['all']['old']!=163976 or len(old_ids)!=885:raise ValueError('Unexpected previous suite')
    if db.execute('pragma quick_check').fetchone()!=('ok',):raise ValueError('Database failed quick_check')

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--label',required=True)
    cli.add_argument('--oracle',default='llvm092')
    cli.add_argument('--previous',default='kwon092final')
    cli.add_argument('--previous-headers',default='kwon092spell')
    args=cli.parse_args()
    audit(args.label,args.oracle,args.previous,args.previous_headers)
