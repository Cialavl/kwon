"""Check build evidence even for files containing no symbol or include query."""
from opencv_built import *
from cpp_ast import Parser
from semantic_server import Project
import cpp_workspace_cache

def main(label):
    db=connect()
    cpp_workspace_cache.INDEX=HOME/'cache'/f'files-{os.getpid()}.sqlite3'
    result=[]
    with Parser() as parser:
        for name,digest,meta in db.execute('select f.path,f.sha,r.meta from files f join runs r on r.file=f.id and r.label=? where f.n=0',(label,)):
            ref=json.loads(meta)
            path=SRC/name
            project=Project(parser,'',immutable=True)
            project.local_modules.select((str(BUILD),'Release',''),str(SRC))
            project.change(str(path),read(path,digest),1)
            data=project.request(dict(op='buildActivity',path=str(path),version=1,line=0,character=0))
            entry=relative(data['source']) if data['source'] else None
            result.append(dict(file=name,reference=ref['group'],source=entry,status=data['status']))
            print(result[-1],flush=True)
            if ref['group']=='outside':assert data['status']=='unobserved'
            else:
                assert data['status'] in ('active','inactive','control','varies')
                assert entry==(ref.get('owner') or name)
    assert len(result)==db.execute('select count(*) from files where n=0').fetchone()[0]
    print(Counter(r['status'] for r in result))
    (HOME/'zero-site-files.json').write_text(json.dumps(result,indent=2),encoding='utf8')

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--oracle',default='llvm092')
    main(cli.parse_args().oracle)
