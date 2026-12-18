"""Use the two real commands for the multiply-owned translation unit. No baseline updates."""
from opencv_built import *
from opencv_built_llvm import oracle,profiles
from opencv_built_score import grade,OK
from cpp_ast import Parser
from semantic_server import Project
from cpp_source_context import SourceIndex
import cpp_workspace_cache as cache

def main(output='target-control.json'):
    db=connect()
    name='apps/version/opencv_version.cpp'
    path=SRC/name
    fid,digest=db.execute('select id,sha from files where path=?',(name,)).fetchone()
    text=read(path,digest)
    sites=db.execute('select id,off,line,col,word,role from sites where file=? order by off',(fid,)).fetchall()
    own={Path(p) for p, in db.execute('select path from files')}
    cache.INDEX=HOME/'cache'/'targets.sqlite3'
    parser=Parser()
    commands,_=profiles()
    choices=commands[path]
    answers={}
    try:
        for row in choices:
            target=re.search(r'([^/]+)\.dir/',row['output'].replace('\\','/'))[1]
            commands[path]=[row] # only the independent reference uses this list
            refs,info=oracle(path,text,sites)
            project=Project(parser,'',immutable=True)
            project.local_modules.select((str(BUILD),'Release',target),str(SRC))
            project.local_modules.sources[SRC]=SourceIndex(SRC)
            unit=project.change(str(path),text,1)
            if not unit.compile_profile or not unit.compile_profile.build:raise ValueError('Command missing')
            counts=Counter()
            for point,ref in zip(sites,refs,strict=True):
                sid,off,line,col,word,role=point
                hits=project.request(dict(path=str(path),version=1,op='definition',line=line-1,character=col-1)) or []
                if ref[1]!='ref' or Path(ref[2][0][0]) not in own:continue
                actual=[]
                for hit in hits:
                    pos=hit['range']['start']
                    dest=[relative(hit['path']),pos['line']+1,pos['character']+1]
                    if dest not in actual:actual.append(dest)
                extra={'condition':True} if any(h.get('kwonCondition') for h in hits) else {}
                counts[grade(ref[2],'single' if len(actual)==1 else 'multi',pack(actual),pack(extra))]+=1
            answers[target]={'commands':len(choices),'database':True,'llvm_errors':info['errors'],
                             'matched':sum(counts[k] for k in OK),'counts':counts,
                             'defines':[flag for flag in unit.compile_profile.flags if 'OPENCV_WIN32_API' in flag]}
    finally:
        commands[path]=choices
        parser.close()
    (HOME/output).write_text(json.dumps(answers,indent=2),encoding='utf8')
    print(answers)

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--output',default='target-control.json')
    main(cli.parse_args().output)
