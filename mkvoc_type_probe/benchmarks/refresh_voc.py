"""Incremental mkvoc editor binding refresh. Never execute project commands.

Publish each translation unit only after all recorded inputs still match. Keep
the previous cache as evidence. Output is separate from all verification sets.
"""
import argparse,hashlib,json,os,shutil,sys,subprocess,re
from concurrent.futures import ThreadPoolExecutor,as_completed
from collections import Counter
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import voc_clang as vc
from voc_f12 import OUT,ROOT,relative,sources
from cpp_navigation import file_modules
from cpp_build_context import revision

def good(p,file):
    try:
        d=json.loads(file.read_bytes())
        if d['digest']!=hashlib.sha256(p.read_text(encoding='utf-8-sig').encode()).hexdigest():return False
        return all(revision(Path(f)) and revision(Path(f))[:2]==(ns,size) for f,ns,size in d['inputs'])
    except (OSError,KeyError,ValueError):return False

def init(out):
    vc.UNITS=out/'interfaces'
    vc.CACHE=out/'staging'
    vc.init()

def stage(out,files):
    units=out/'interfaces'
    units.mkdir(parents=True,exist_ok=True)
    catalog={}
    from cpp_navigation import source_roots
    from cpp_environment import project_sources
    external={p for p in project_sources() if not p.is_relative_to(ROOT)}
    for sdk,_ in source_roots():
        external.update(sdk.glob('*.cppm'))
    seen=set()
    for p in [*sorted(external),*files]:
        if p.suffix not in ('.ixx','.cppm') or not p.is_file():continue
        for name,role,loc in file_modules(p,revision(p)):
            if role!='interface':continue
            copy=units/(name.replace(':','-')+'.hpp')
            if name in catalog and Path(catalog[name]['file'])!=p:seen.add(name)
            catalog[name]=dict(file=str(p),copy=copy.as_posix())
    for n in seen:del catalog[n]
    for info in catalog.values():
        text=Path(info['file']).read_text(encoding='utf-8-sig')
        code,info['imports']=vc.project(text,catalog)
        info['includes']=vc.INCLUDE.findall(text)
        vc.write(Path(info['copy']),'#pragma once\n'+code)
    vc.write(units/'options.json',json.dumps(vc.arguments()))
    vc.write(units/'modules.json',json.dumps(catalog,ensure_ascii=False))
    return catalog

def paired_consumer(p):
    # A matching implementation and direct include give us a real preamble.
    # Do not assign an arbitrary translation unit to a shared SDK header.
    if p.suffix.lower() not in ('.h','.hpp','.hh','.hxx'):return
    src=p.with_suffix('.cpp')
    if not src.is_file():return
    text=vc.source(src)
    for m in re.finditer(r'(?m)^\s*#\s*include\s*"([^"\n]+)"',text):
        if any((root/m[1]).resolve()==p.resolve() for root in (src.parent,ROOT,*vc.environment(src).includes)):
            return src,text[:m.start()]

def isolated(out,p,instantiate):
    # A libclang native crash should never discard the remaining jobs.
    command=[sys.executable,'-E','-s','-B','-X','utf8',__file__,out.name,'--one',str(p)]
    if instantiate:command.append('--instantiate')
    for mode in ([],['--basic']):
        child=subprocess.run(command+mode,capture_output=True,timeout=120)
        if child.returncode==0:
            return (*json.loads(child.stdout.splitlines()[-1]),bool(mode))
    raise RuntimeError((child.returncode,child.stderr.decode('utf8','replace')[-512:]))

def refresh(out,jobs,instantiate):
    all_files=list(sources())
    before={p:revision(p) for p in all_files}
    work=[p for p in all_files if not good(p,OUT/'bindings'/(relative(p)+'.json'))]
    work.sort(key=lambda p:-p.stat().st_size)
    print('invalidated',len(work),'of',len(all_files),flush=True)
    if not work:return 0
    catalog=stage(out,all_files)
    summary=Counter()
    with ThreadPoolExecutor(max_workers=jobs) as pool,(
        out/'updates.jsonl').open('a',encoding='utf8') as log:
        futures={pool.submit(isolated,out,p,instantiate):p for p in work}
        for i,f in enumerate(as_completed(futures),1):
            p=futures[f]
            name=relative(p)
            record=dict(file=name)
            try:
                _,n,errors,pch,elapsed,basic=f.result()
                record.update(references=n,errors=errors,pch=pch,seconds=elapsed,basic=basic)
                staged=out/'staging'/(name+'.json')
                dest=OUT/'bindings'/(name+'.json')
                data=json.loads(staged.read_bytes())
                if (not good(p,staged) or any(Path(q) in before and before[Path(q)]!=revision(Path(q))
                                              for q,_,_ in data['inputs'])):
                    record['status']='changed'
                elif errors and not n:
                    record['status']='no-evidence'
                else:
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    if dest.is_file():
                        backup=out/'prior'/(name+'.json')
                        backup.parent.mkdir(parents=True,exist_ok=True)
                        if not backup.exists():shutil.copyfile(dest,backup)
                    os.replace(staged,dest)
                    record['status']='published'
            except Exception as e:
                record.update(status='failed',error=str(e))
            summary[record['status']]+=1
            print(json.dumps(record),file=log,flush=True)
            if i%25==0:print(i,summary,flush=True)
    print(summary)
    return int(any(summary[k] for k in ('failed','changed','no-evidence')))

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('run')
    cli.add_argument('--jobs',type=int,default=3)
    cli.add_argument('--one',type=Path,help=argparse.SUPPRESS)
    cli.add_argument('--basic',action='store_true',help=argparse.SUPPRESS)
    cli.add_argument('--instantiate',action='store_true',help='Collect extra implicit instantiation events')
    args=cli.parse_args()
    if args.one:
        init(OUT/args.run)
        result=vc.collect(args.one,True,not args.basic,args.instantiate and not args.basic)
        if not result[1] and result[2] and (context:=paired_consumer(args.one)):
            result=vc.collect(args.one,True,not args.basic,consumer=context)
        print(json.dumps(result))
        sys.exit(0)
    sys.exit(refresh(OUT/args.run,args.jobs,args.instantiate))
