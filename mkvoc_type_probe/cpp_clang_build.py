"""Generate private per-translation-unit semantic data from trusted local projects."""
import argparse
import atexit
from concurrent.futures import ProcessPoolExecutor,ThreadPoolExecutor,as_completed
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Timer,get_ident
from time import monotonic

from cpp_clang_ast import read_ast
from cpp_dependencies import CPP,scan,worker_budget
from cpp_environment import Environment,SNAPSHOT,database,extract,find_header

CACHE = SNAPSHOT/'clang'
FORMAT = 2


def stamp(path):
    info = path.stat()
    return info.st_mtime_ns,info.st_size


def key(text):
    return sha256(text.encode('utf8')).hexdigest()


def contents(raw):
    return sha256(raw.removeprefix(b'\xef\xbb\xbf').replace(b'\r\n',b'\n')).hexdigest()


def project_root(db):
    return db.parent.parent if db.parent.name=='build' else db.parent


def storage(db):
    return CACHE/key(str(db).casefold())


def tool():
    # Never launch a compiler or a command named by the workspace.
    location = shutil.which('clang.exe' if os.name=='nt' else 'clang')
    if not location or not Path(location).is_absolute():
        raise FileNotFoundError('Clang is not installed on the tool path')
    return Path(location)


def profile(file,args,directory,db):
    settings = extract(args,directory,db)
    version = {'201402L':'14','201703L':'17','202002L':'20','202302L':'23'}[settings.language]
    flags = ['--no-default-config','-x','c++','-std=c++'+version,'-fsyntax-only','-w','-fno-color-diagnostics']
    if '/GR-' in args or '-fno-rtti' in args:
        flags.append('-fno-rtti')
    if '-fno-exceptions' in args:
        flags.append('-fno-exceptions')
    if settings.msvc_stl:
        flags.append('-nostdlibinc' if settings.system else '-nostdinc')
    for folder in (*settings.includes,*settings.system):
        if folder.is_absolute() and not folder.drive.startswith('\\\\'):
            flags.append('-I'+str(folder))
    for f in settings.forced:
        header,_=find_header(file,Path(f),True,settings)
        if header:flags.extend(['-include',str(header)])
    for flag in settings.flags:
        flags.append('-'+flag[1:])
    return flags


def plan(db):
    root = project_root(db)
    entries = database(db,stamp(db)[0])
    result = {}
    for file,(args,directory,_) in entries.items():
        if file.suffix.lower() not in CPP or not file.is_relative_to(root):
            continue
        file = file.resolve()
        if not file.is_relative_to(root):
            continue
        if any(s.lower().startswith(('/reference','/ifc','/interface','-fmodule')) for s in args):
            continue
        result[file] = profile(file,args,directory,db)
    return result


def write_atomic(file,data):
    raw = json.dumps(data,separators=(',',':')).encode('utf8')
    if file.is_file() and file.read_bytes()==raw:
        return
    tmp = file.with_suffix(f'.{os.getpid()}.{get_ident()}.tmp')
    tmp.write_bytes(raw)
    tmp.replace(file)


def publish(directory,prefix,data):
    # Publish immutable artifacts first. Until the manifest changes, all
    # readers (including running editor sessions) retain the previous set.
    raw = json.dumps(data,separators=(',',':')).encode('utf8')
    dest = directory/(prefix+'-'+sha256(raw).hexdigest()+'.json')
    if not dest.is_file():
        tmp = dest.with_suffix(f'.{os.getpid()}.{get_ident()}.tmp')
        tmp.write_bytes(raw)
        tmp.replace(dest)
    return dest.name


def signature(clang,flags):
    return key(repr((FORMAT,str(clang),stamp(clang),flags)))


def valid(data):
    return all(list(stamp(Path(f)))==info[:2] for f,info in data['inputs'].items())


def dependencies(file,root):
    # Makefile words use escaped spaces. Clang writes absolute paths for
    # absolute inputs and -I roots. Ignore platform SDK files outside the project.
    source = file.read_text(encoding='utf8').replace('\\\n',' ').partition(':')[2]
    for word in re.findall(r'(?:\\ |[^\s])+',source):
        path = Path(word.replace('\\ ',' ').replace('$$','$'))
        if path.is_relative_to(root) and path.resolve().is_relative_to(root) and path.is_file():
            yield path


def collect(root,file,clang,flags,overlays):
    with TemporaryDirectory(dir=CACHE) as tmp:
        tmp = Path(tmp)
        cmd = [str(clang),*flags,'-MD','-MF',str(tmp/'inputs.d'),'-MT','unit']
        if overlays:
            roots = []
            for i,(source,content) in enumerate(overlays.items()):
                if not source.is_absolute() or not source.resolve().is_relative_to(root):
                    raise ValueError('Overlay outside project')
                buffer = tmp/f'buffer-{i}'
                buffer.write_bytes(content)
                roots.append({'type':'file','name':str(source),'external-contents':str(buffer)})
            vfs = tmp/'overlay.json'
            vfs.write_text(json.dumps({'version':0,'use-external-names':False,'roots':roots}),encoding='utf8')
            cmd.extend(['-ivfsoverlay',str(vfs)])
        cmd.extend(['-Xclang','-ast-dump',str(file)])
        env = {k:v for k,v in os.environ.items() if k.upper() not in
               ('CL','_CL_','CCC_OVERRIDE_OPTIONS','CPATH','CPLUS_INCLUDE_PATH','DEPENDENCIES_OUTPUT')}
        with (tmp/'errors').open('wb') as errors,subprocess.Popen(
                cmd,cwd=tmp,env=env,stdout=subprocess.PIPE,stderr=errors,stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as proc:
            timer = Timer(300,proc.kill)
            timer.start()
            try:
                links,seen = read_ast(proc.stdout,root,overlays)
                status = proc.wait()
            finally:
                timer.cancel()
                if proc.poll() is None:
                    proc.kill()
        if status:
            raise ValueError((tmp/'errors').read_text(encoding='utf8',errors='replace')[:1200] or f'Clang exit {status}')
        files = sorted({file,*seen,*dependencies(tmp/'inputs.d',root)})
        ids = {p:i for i,p in enumerate(files)}
        inputs = {str(p):[*stamp(p),contents(overlays[p] if p in overlays else p.read_bytes())] for p in files}
        rows = [[ids[f],l,c,n,[[ids[df],dl,dc,ty,rank] for df,dl,dc,ty,rank in sorted(hits)]]
                for (f,l,c,n),hits in sorted(links.items())]
        return dict(signature=signature(clang,flags),inputs=inputs,rows=rows)


def metadata(dest,data):
    return dict(artifact=stamp(dest),signature=data['signature'],
                inputs={p:values[:2] for p,values in data['inputs'].items()})


def cached_native(dest,clang,flags,summary=None):
    try:
        if (summary and tuple(summary['artifact'])==stamp(dest) and
                summary['signature']==signature(clang,flags) and valid(summary)):
            return dest.name,summary
        prior = json.loads(dest.read_bytes())
        if prior['signature']==signature(clang,flags) and valid(prior):
            return dest.name,metadata(dest,prior)
    except (KeyError,OSError,ValueError):
        pass


def build_native(db,file,clang,flags):
    data = collect(project_root(db),file,clang,flags,{})
    name = publish(storage(db),'unit',data)
    return name,len(data['rows']),metadata(storage(db)/name,data)


@lru_cache(maxsize=1)
def syntax_worker():
    from cpp_ast import Parser
    parser = Parser()
    atexit.register(parser.close)
    return parser


def build_syntax(db,file,profile):
    text = file.read_text(encoding='utf-8-sig')
    tree = syntax_worker().parse(text,file,profile)
    data = tree.snapshot()
    data['digest'] = contents(text.encode('utf8'))
    return publish(storage(db),'syntax',data),len(data['nodes']),None


def previous(directory,initial):
    try:
        manifest = json.loads((directory/'manifest.json').read_bytes())
        if manifest['version']==FORMAT:
            if 'graph' in manifest and tuple(manifest['config'])==initial:
                graph = json.loads((directory/manifest['graph']).read_bytes())
                return manifest['units'],graph
            return manifest['units'],{}
    except (OSError,ValueError,KeyError,TypeError):
        pass
    return {},{}


def build(db,jobs=None,entry=None):
    started = monotonic()
    db = db.resolve(strict=True)
    if db.name!='compile_commands.json':
        raise ValueError('Expected a compilation database')
    initial = stamp(db)
    directory = storage(db)
    directory.mkdir(exist_ok=True,parents=True)
    commands = plan(db)
    old,prior = previous(directory,initial)
    old_roots = {prior['nodes'][i]['file']:prior['nodes'][i] for i in prior.get('roots',())}
    old_trees = {(n['file'],n['signature']):n['syntax'] for n in prior.get('nodes',()) if 'syntax' in n}
    budget = worker_budget(jobs)
    checks,active,units,syntax = {},{},{},set()
    generated,reused = [],[]
    clang = None
    with (ProcessPoolExecutor(max_workers=budget) as pool,
          ThreadPoolExecutor(max_workers=budget,thread_name_prefix='kwon-cache') as cache):
        def start(file,info,profile):
            nonlocal clang
            if file not in commands or info.module or info.imports or info.header_units:
                syntax.add(file)
                if 'syntax' not in old_roots.get(str(file),{}):
                    active[pool.submit(build_syntax,db,file,profile)] = file
                return
            clang = clang or tool()
            name = old.get(str(file),key(str(file).casefold())+'.json')
            dest = directory/name
            if dest.is_file():
                meta = old_roots.get(str(file),{}).get('native')
                checks[file] = cache.submit(cached_native,dest,clang,commands[file],meta)
            else:
                active[pool.submit(build_native,db,file,clang,commands[file])] = file

        graph = scan(db,project_root(db),budget,entry,start,prior)
        rows = graph['nodes']
        roots = {Path(rows[i]['file']):i for i in graph['roots']}
        if graph['errors']:
            raise ValueError(f"Unreadable project dependencies: {graph['errors']}")
        for file,check in checks.items():
            node = rows[roots[file]]
            old_root = old_roots.get(str(file))
            hit = check.result()
            if hit and (not old_root or old_root['signature']==node['signature']):
                units[str(file)],node['native'] = hit
                reused.append(str(file))
            else:
                active[pool.submit(build_native,db,file,clang,commands[file])] = file

        # Clang has processed ordinary headers in their actual TU context.
        # Named modules use the source frontend, including their project headers.
        needed = {roots[file] for file in syntax}
        todo = list(needed)
        while todo:
            for child,kind in rows[todo.pop()]['edges']:
                if kind=='include' and child not in needed:
                    needed.add(child)
                    todo.append(child)
        active = {f:(roots[p],p in syntax) for f,p in active.items()}
        scheduled = {i for i,_ in active.values()}
        for level in graph['levels']:
            for group in level:
                for i in group:
                    if i not in needed or i in scheduled:
                        continue
                    node = rows[i]
                    name = old_trees.get((node['file'],node['signature']))
                    if name and (directory/name).is_file():
                        node['syntax'] = name
                        reused.append(node['file'])
                        continue
                    config = graph['contexts'][node['profile']]
                    profile = Environment(**{**config,'includes':tuple(map(Path,config['includes']))})
                    file = Path(node['file'])
                    active[pool.submit(build_syntax,db,file,profile)] = i,True
        for task in as_completed(active):
            i,is_syntax = active[task]
            node = rows[i]
            name,count,summary = task.result()
            if is_syntax:
                node['syntax'] = name
            else:
                units[node['file']] = name
                node['native'] = summary
            generated.append(node['file'])
            print(Path(node['file']).name,count,'nodes' if is_syntax else 'links',flush=True)

    if stamp(db)!=initial or any(stamp(Path(n['file']))!=n['stamp'] for n in rows):
        raise ValueError('Index inputs changed during scan, previous index retained')
    stable = {k:v for k,v in graph.items() if k not in ('peakScheduled','filesRead','filesReused')}
    graph_name = publish(directory,'graph',stable)
    record = dict(version=FORMAT,config=initial,units=dict(sorted(units.items())),graph=graph_name)
    write_atomic(directory/'manifest.json',record)
    elapsed = monotonic()-started
    print(f"Indexed {len(roots)} translation units, {graph['filesRead']} read, {graph['filesReused']} reused, "
          f"{len(graph['levels'])} layers, {len(graph['cycles'])} cycles, "
          f"{len(reused)} cached, {len(generated)} generated, jobs={budget}, {elapsed:.3f}s")
    return dict(graph=graph,reused=reused,generated=generated,seconds=elapsed)


if __name__=='__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('database',type=Path)
    ap.add_argument('--jobs','-j',type=int,help='maximum parallel workers per stage')
    ap.add_argument('--entry',type=Path,help='preferred entry relative to the project root')
    args = ap.parse_args()
    build(args.database,args.jobs,args.entry)
