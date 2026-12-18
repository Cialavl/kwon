"""Focused, read-only source fixtures for implicit SDK headers and direct initialization."""
from pathlib import Path
import json, shutil, sys
from time import monotonic
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from cpp_ast import Parser
from cpp_environment import ROOT,SNAPSHOT
from semantic_server import Project
import cpp_workspace_cache as cache

BASE=SNAPSHOT/'functional'/'navigation'
SDK=Path('C:/Program Files (x86)/Windows Kits/10/Include/10.0.26100.0/um')
MK=ROOT.parent/'imgui_mk'
LESSON='lesson63_audio_review_desk'
CASES={
    'apps/gallery/llvm/gallery_run.cpp':[(38,'SetUnhandledExceptionFilter','errhandlingapi.h',74),
        (39,'SetUnhandledExceptionFilter','errhandlingapi.h',74),(38,'LPTOP_LEVEL_EXCEPTION_FILTER','errhandlingapi.h',35),
        (29,'RtlCaptureStackBackTrace','winnt.h',23046)],
    'imgui_mk/llvm/platform_impl.cpp':[(50,'MultiByteToWideChar','stringapiset.h',123),
        (58,'GetFileAttributesW','fileapi.h',607),(96,'SHOpenFolderAndSelectItems','ShlObj_core.h',785)],
    'imgui_mk/llvm/platform_sdl3.cpp':[(31,'SetEvent','synchapi.h',322),(36,'CreateWaitableTimerExW','synchapi.h',648)],
    'imgui_mk/llvm/window_impl.cpp':[(53,'timeBeginPeriod','timeapi.h',77)],
    'test/bench_acceptance.cpp':[(181,'GetProcessTimes','processthreadsapi.h',137),(181,'GetCurrentProcess','processthreadsapi.h',148)],
    'test/wg2_native_acceptance_test.cpp':[(699,'SetForegroundWindow','WinUser.h',8641)],
    'test/wg2_window_post_native_test.cpp':[(396,'ShowWindow','WinUser.h',4520),(470,'SendMessageW','WinUser.h',3711)]}

def copy():
    BASE.mkdir(exist_ok=True,parents=True)
    cache.INDEX=BASE/'probe.sqlite3'
    root=BASE/'sdk'
    db=MK/'build/release'
    src=json.loads((db/'compile_commands.json').read_text(encoding='utf-8-sig'))
    rows=[]
    for name in CASES:
        file=MK/name
        dst=root/name
        dst.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(file,dst)
        row=next(r for r in src if Path(r['file'])==file)
        row['file']=str(dst)
        row['directory']=str(root)
        # Keep the actual target flags. Never execute the command.
        row['command']=row['command'].replace(str(file),str(dst))
        for token in row['command'].split():
            if token.startswith('@') and token.endswith('.modmap'):
                p=Path(token[1:])
                if not p.is_absolute() and '..' not in p.parts and (db/p).is_file():
                    (root/p).parent.mkdir(exist_ok=True,parents=True)
                    shutil.copyfile(db/p,root/p)
        rows.append(row)
    for p in (MK/'imgui_mk/src').glob('*.h'):
        shutil.copyfile(p,root/'imgui_mk/src'/p.name)
    (root/'CMakeFiles').mkdir(exist_ok=True)
    shutil.copyfile(db/'CMakeFiles/CMakeConfigureLog.yaml',root/'CMakeFiles/CMakeConfigureLog.yaml')
    (root/'compile_commands.json').write_text(json.dumps(rows),encoding='utf8')
    course=ROOT.parent/'mkui_learn/samples'/LESSON
    for f in [course/'CMakeLists.txt',*(course/'src').rglob('*.cpp'),*(course/'src').rglob('*.cppm')]:
        dst=BASE/LESSON/f.relative_to(course)
        dst.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(f,dst)

def run():
    copy()
    results=[]
    def check(case,success,actual):
        results.append(dict(case=case,passed=bool(success),actual=actual))
        if not success:print('FAIL',case,str(actual)[:160],flush=True)
    with Parser() as parser:
        for name,cases in CASES.items():
            file=BASE/'sdk'/name
            session=Project(parser,'')
            text=file.read_text(encoding='utf-8-sig')
            start=monotonic()
            u=session.change(str(file),text,1)
            profile=u.compile_profile
            check(name+' environment',profile and profile.origin.endswith('CMakeConfigureLog.yaml') and
                  profile.system[0].parent.name=='14.52.37025',str(profile and profile.origin))
            def query(op,line,word):
                col=text.split('\n')[line-1].index(word)
                return session.request(dict(op=op,path=str(file),version=1,line=line-1,character=col+1))
            for i,row in enumerate(text.split('\n'),1):
                if '#include <' in row:
                    header=row.partition('<')[2].partition('>')[0]
                    if (SDK/header).is_file():
                        hits=query('definition',i,header)
                        check(name+' '+header,[Path(h['path']) for h in hits]==[SDK/header],hits)
            for i,word,path,line in cases:
                hits=query('definition',i,word)
                expected=(SDK/path).read_text(encoding='utf-8-sig',errors='replace').split('\n')[line-1].index(word)
                actual=[(Path(h['path']),h['range']['start']['line']+1,h['range']['start']['character']) for h in hits]
                check(f'{name} {i} {word}',actual==[(SDK/path,line,expected)],str(actual))
            i,word,_,_=cases[0]
            detail=query('hover',i,word)
            check(name+' hover',detail and word in detail['text'],detail)
            tokens=query('tokens',i,word)
            kind=[k for l,c,n,k,f in tokens if l==i-1 and c==text.split('\n')[i-1].index(word)]
            check(name+' tokens',kind==['function'],kind)
            check(name+' syntax',not u.tree.diagnostics,u.tree.diagnostics)
            print(name,'diagnostics',len(u.tree.diagnostics),'elapsed',round(monotonic()-start,2),flush=True)
        file=BASE/LESSON/'llvm/main.cpp'
        text=file.read_text(encoding='utf-8-sig')
        session=Project(parser,'')
        u=session.change(str(file),text,1)
        engine=MK/'imgui_mk/modules/engine.cppm'
        for i,word,path,line in [(7,'studio',engine,232),(8,'history',engine,237),
                (8,'studio',file,7),(17,'studio',file,7),(7,'Window',engine,212),
                (7,'Studio',file.parent/'windows/studio.cppm',7),(3,'studio',file.parent/'windows/studio.cppm',1)]:
            hits=query('definition',i,word)
            actual=[(Path(h['path']),h['range']['start']['line']+1 if 'range' in h else h['line']+1) for h in hits]
            check(f'lesson {i} {word}',actual==[(path,line)],str(actual))
        refs=query('references',7,'studio')
        sites=sorted((h['range']['start']['line']+1,h['range']['start']['character']+1) for h in refs)
        check('variable references',sites==[(7,24),(8,33),(11,5),(12,5),(13,23),(14,5),(14,24),(15,5),(15,26),(17,5)],sites)
    (BASE/'results.json').write_text(json.dumps(results,indent=2),encoding='utf8')
    print('passed',sum(item['passed'] for item in results),'/',len(results))
    return int(not all(item['passed'] for item in results))

if __name__=='__main__':sys.exit(run())
