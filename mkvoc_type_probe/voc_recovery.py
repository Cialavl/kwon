"""Collect supplementary evidence for incomplete C++ translation units.

The active sources are never written. In particular, an ill-formed call has
no resolved callee. A speculative result type may be used only to suggest
downstream members, and is kept separate from ordinary compiler references.
"""
from pathlib import Path
from functools import lru_cache
from collections import defaultdict,Counter
import json,hashlib,re,sys,subprocess,os,argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
import voc_clang as cc
from voc_f12 import ROOT,OUT,relative,sources
from cpp_build_context import revision

@lru_cache(128)
def adapters(header):
    # Candidate has the same tag type and returns a wrapper that explicitly
    # takes the invocation result of a function object. Names are immaterial.
    text=cc.source(header)
    wrappers=set()
    for m in re.finditer(r'\b(?:struct|class)\s+(\w+)\s*\{([^{}]+)',text):
        if re.search(r'\bstd::invoke_result_t\s*<\s*\w+\s*&?\s*>',m[2]):wrappers.add(m[1])
    choices=defaultdict(set)
    pattern=(r'\bauto\s+(\w+)\s*\(\s*([\w:]+)\s*<\s*\w+\s*>\s*,\s*'
             r'(\w+)\s+\w+\s*\)\s*\{\s*return\s+(\w+)\s*<\s*\w+,\s*(\w+)\s*>')
    for name,tag,arg,result,param in re.findall(pattern,text):
        if result in wrappers and param==arg:choices[tag].add(name)
    return choices

def adapter(d,callee):
    candidates=set()
    for note in d.children:
        if ('constraints not satisfied' not in note.spelling or 'lambda at' not in note.spelling
                or not note.location.file):continue
        p=Path(str(note.location.file))
        if p not in cc.files:continue
        decl=cc.line_at(p,note.location.line)
        match=re.search(r'\b'+re.escape(callee)+r'\s*\(\s*([\w:]+)\s*<\s*\w+\s*>\s*,',decl)
        if match:candidates.update(adapters(p).get(match[1],()))
    if len(candidates)==1:return candidates.pop()

@lru_cache(1)
def wrapping_examples():
    """Find the unique adapter already used by multiple other callers.
    Never export a link for the missing nested alias itself.
    """
    cases=defaultdict(lambda:defaultdict(set))
    pattern=(r'\bdecltype\(\s*((?:\w+::)+\w+)\(\s*((?:\w+::)+)(\w+)\(\s*\)\s*\)\s*\)'
             r'\s+\w+\s*\{\s*\2\3\(\s*\)\s*\}')
    for path in cc.modules:
        if path.is_relative_to(ROOT):
            for wrapper,ns,fn in re.findall(pattern,cc.source(path)):
                cases[fn][wrapper].add(path)
    return {fn:(w,refs) for fn,options in cases.items() if len(options)==1
            for w,refs in options.items() if len(refs)>1}

def project_errors(file,tu,code,args,dependencies):
    inputs={}
    repairs={}
    changed={}
    counts=Counter()
    def errors(view):
        return [d for d in view.diagnostics if d.severity>=3]
    original=errors(tu)
    view=tu
    for attempt in range(3):
        new={}
        for d in errors(view):
            if not d.location.file:continue
            path=Path(str(d.location.file))
            if path!=file and path not in cc.files:continue
            if path not in inputs:inputs[path]=(code if path==file else cc.source(path)).split('\n')
            lines=inputs[path]
            n=d.location.line-1
            if not 0<=n<len(lines) or (path,n) in changed:continue
            row=lines[n]
            a=len(row.encode()[:d.location.column-1].decode(errors='replace'))
            if d.spelling=='expected expression':
                sites=[m for m in re.finditer(r'(?:\.|->)\s*(\w+)\s*<[^;]+?>\s*\(\s*\)',row)
                       if m.start()<a<=m.end()]
                if len(sites)==1:
                    k=sites[0].start(1)
                    new[path,n,k]=(k,'template ','syntax')
                continue
            if d.spelling.startswith("no type named '"):
                m=re.search(r'\bdecltype\(\s*(\w+)\(\)\s*\)::(\w+)\s*;',row)
                if m and m.start(2)==a and m[1] in wrapping_examples():
                    wrapper,examples=wrapping_examples()[m[1]]
                    dependencies.update(examples)
                    new[path,n,m.start()]=(m.end(2),'decltype('+wrapper+'('+m[1]+'()))','inferred')
                continue
            err=re.fullmatch(r"no matching function for call to '(\w+)'",d.spelling)
            if not err or not re.match(re.escape(err[1])+r'\s*\([^,;]*,\s*\[\s*\]\s*(?:\(\s*\))?\s*\{',row[a:]):continue
            replacement=adapter(d,err[1])
            if replacement and replacement!=err[1]:
                new[path,n,a]=(a+len(err[1]),replacement,'inferred')
        if not new:break
        for (p,n,a),(end,repl,kind) in sorted(new.items(),reverse=True):
            row=inputs[p][n]
            inputs[p][n]=row[:a]+repl+row[end:]
            changed[p,n]=True
            counts[kind]+=1
        repairs.update(new)
        buf={p:'\n'.join(inputs[p]) for p,n in changed}
        buf.setdefault(file,code)
        view=cc.idx.parse(str(file),args=args,unsaved_files=[(str(p),s) for p,s in buf.items()],options=513)
    if len(errors(view))>=len(original):
        return tu,{},Counter()
    return view,repairs,counts

def consumers(files):
    matches=defaultdict(list)
    headers={p for p in files if p.suffix.lower() in ('.h','.hpp','.hh','.hxx','.inl')}
    for f in files:
        if f.suffix not in ('.cpp','.ixx','.cppm','.cc'):continue
        text=cc.source(f)
        for m in re.finditer(r'(?m)^\s*#\s*include\s*"([^"\n]+)"',text):
            for root in (f.parent,ROOT,*cc.environment(f).includes):
                p=(root/m[1]).resolve()
                if not p.is_file():continue
                if p in headers:matches[relative(p)].append((relative(f),m.start()))
                break
    return matches

def context(p,folder):
    if p.suffix not in ('.h','.hpp','.hh','.hxx','.inl'):return
    rows=json.loads((folder/'contexts.json').read_bytes()).get(relative(p),[])
    result=[]
    seen=set()
    for name,offset in sorted(rows,key=lambda item:(Path(item[0]).stem!=p.stem,len(item[0]))):
        f=ROOT/name
        prefix=cc.source(f)[:offset]
        if not prefix.strip() or prefix in seen:continue
        if prefix.count('{')!=prefix.count('}'):continue
        seen.add(prefix)
        result.append((f,prefix))
    return result

def analyze(folder,p,events=True):
    from benchmarks.refresh_voc import init
    init(folder)
    dependencies={p}
    groups=defaultdict(set)
    tags={}
    samples=[]
    def visitor(file,tu,code,args):
        before=[d.spelling for d in tu.diagnostics if d.severity>=3]
        view,edits,counts=project_errors(file,tu,code,args,dependencies)
        errors=[d.spelling for d in view.diagnostics if d.severity>=3]
        group='inferred' if counts['inferred'] else 'context'
        samples.append(dict(before=len(before),after=len(errors),errors=[s[:145] for s in errors[:12]],changes=counts))
        for hit in view.get_includes():
            if not hit.include:continue
            dep=Path(str(hit.include))
            if dep in cc.files:dependencies.add(cc.files[dep])
            elif dep.is_relative_to(ROOT):dependencies.add(dep)
        # Never map a modified spelling back onto the user's original file.
        changed={(f,i) for f,i,_ in edits}
        def add(site,hit):
            if not hit or site[2] is None or (file,site[0]) in changed:return
            if hit[:3]==(file,site[0],site[1]) or (cc.files.get(hit[0],hit[0]),hit[1]) in changed:return
            if not hit[0].is_file():return
            groups[site].add(hit)
            tags[site]=group
        disabled=cc.skipped(view,file)
        for alternate,selected in cc.contexts(view,file,code,args,disabled) if not edits else [(view,None)]:
          for tok,cur in cc.annotated(alternate):
            if selected is not None and tok.location.line not in selected:continue
            if not cur.referenced:continue
            loc=tok.location
            col=cc.utf16(cc.line_at(file,loc.line),loc.column,tok.spelling)
            if col is None:continue
            add((loc.line-1,col,tok.spelling),cc.destination(cur.referenced,tok.spelling,{}))
        if events:
            instances={}
            cc.instance_references(view,file,None,instances)
            for site,targets in instances.items():
                if site not in groups and len(targets)==1:add(site,next(iter(targets)))
    ctx=context(p,folder)
    if ctx:
        for consumer,src in ctx:
            dependencies.add(consumer)
            cc.collect(p,True,True,visitor=visitor,consumer=(consumer,src))
    else:cc.collect(p,True,True,visitor=visitor)
    paths={p:0}
    for f in sorted(dependencies):paths.setdefault(f,len(paths))
    records=[]
    recovered=[]
    for k,targets in sorted(groups.items()):
        if len(targets)!=1:continue
        f,l,x,*tail=next(iter(targets))
        records.append([*k,paths.setdefault(f,len(paths)),l,x,*tail])
        if tags[k]=='inferred':recovered.append(k)
    inputs=[[str(f),*revision(f)[:2]] for f in paths]
    doc=dict(rows=records,digest=hashlib.sha256(cc.source(p).encode()).hexdigest(),inputs=inputs,
             recovery_sites=recovered,evidence=samples,events=events)
    out=folder/'pending'/(relative(p)+'.json')
    out.parent.mkdir(exist_ok=True,parents=True)
    out.write_text(json.dumps(doc,ensure_ascii=False,separators=(',',':')),encoding='utf8')
    return [len(records),len(recovered),[(v['before'],v['after'])for v in samples]]

def invoke(folder,p):
    cmd=[sys.executable,'-E','-s','-B','-X','utf8',__file__,folder.name,'--one',str(p)]
    for mode in ([],['--no-events']):
        r=subprocess.run(cmd+mode,capture_output=True,timeout=240)
        if not r.returncode:return json.loads(r.stdout.splitlines()[-1])
    raise RuntimeError((r.returncode,r.stderr[-450:].decode('utf8','replace')))

def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('name')
    cli.add_argument('--jobs',type=int,default=3)
    cli.add_argument('--only',default='')
    cli.add_argument('--list',type=Path)
    cli.add_argument('--one',type=Path)
    cli.add_argument('--no-events',action='store_true')
    cli.add_argument('--publish',action='store_true')
    a=cli.parse_args()
    folder=OUT/a.name
    if a.one:
        print(json.dumps(analyze(folder,a.one,not a.no_events)))
        return
    from benchmarks.refresh_voc import stage,good
    files=list(sources())
    digest={relative(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    if not (folder/'contexts.json').exists():
        stage(folder,files)
        (folder/'contexts.json').write_text(json.dumps(consumers(files)),encoding='utf8')
        (folder/'manifest.json').write_text(json.dumps(digest),encoding='utf8')
    if json.loads((folder/'manifest.json').read_bytes())!=digest:raise RuntimeError('Project changed during analysis')
    selected=set(a.list.read_text(encoding='utf-8-sig').splitlines()) if a.list else None
    todo=[p for p in files if re.search(a.only,relative(p)) and (selected is None or relative(p) in selected)]
    if a.publish:
        ready=[]
        for p in todo:
            f=folder/'pending'/(relative(p)+'.json')
            if not good(p,f):raise RuntimeError('Missing or stale '+str(f))
            ready.append((f,OUT/'supplement'/(relative(p)+'.json')))
        for src,dst in ready:
            dst.parent.mkdir(parents=True,exist_ok=True)
            tmp=dst.with_suffix('.tmp')
            tmp.write_bytes(src.read_bytes())
            os.replace(tmp,dst)
        print('published',len(ready))
        return
    todo.sort(key=lambda p:-p.stat().st_size)
    failed=0
    with ThreadPoolExecutor(max_workers=a.jobs) as pool,(folder/'run.jsonl').open('a',encoding='utf8') as out:
        tasks={pool.submit(invoke,folder,p):p for p in todo if not (folder/'pending'/(relative(p)+'.json')).is_file()}
        for future in as_completed(tasks):
            try:record=future.result()
            except Exception as exc:
                record=str(exc)
                failed+=1
            print(json.dumps([relative(tasks[future]),record]),file=out,flush=True)
    print('processed',len(tasks),'failed',failed)
    return int(bool(failed))
if __name__=='__main__':sys.exit(main())