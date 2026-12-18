"""Index real explicit template instances and constrained expressions.
No editor result tables or previous benchmark answers are used as inputs.
"""
from pathlib import Path
from collections import defaultdict
import re,hashlib,json,argparse,os
from benchmarks.refresh_voc import stage,init,good
import voc_clang as cc
from voc_f12 import OUT,ROOT,sources,relative
from cpp_build_context import revision

def guards(code):
    # A requires-parameter gets a concrete type only if the source contains
    # one positive static assertion using that concept with one type.
    pattern=r'template\s*<\s*(?:class|typename)\s+(\w+)\s*>\s*concept\s+(\w+)\s*=\s*requires\s*\(([^()]*)\)\s*\{'
    for m in re.finditer(pattern,code):
        types=set(re.findall(r'\bstatic_assert\s*\(\s*'+re.escape(m[2])+r'\s*<\s*([\w:]+)\s*>\s*\)\s*;',code))
        if len(types)!=1:continue
        ty=types.pop()
        row=code.count('\n',0,m.start(3))
        if '\n' in m[3]:continue
        end=code.find('\n};',m.end())
        if end<0:continue
        params=re.sub(r'\b'+m[1]+r'\b',ty,m[3])
        yield m.start(3),m.end(3),params,range(row+1,code.count('\n',0,end)+1)
    # Narrow a generic visitor only inside an exact is_same_v branch.
    for m in re.finditer(r'using\s+(\w+)\s*=\s*std::(?:decay_t|remove_cvref_t)<decltype\((\w+)\)>;',code):
        prior=code[:m.start()].rstrip()
        if not re.search(r'\(\s*const\s+auto\s*&\s*'+m[2]+r'\s*\)\s*\{\s*$',prior):continue
        if '__kwon_ref' in code:continue
        at=m.end()
        yield at,at,' const auto& __kwon_ref = '+m[2]+';',()
        branch=re.compile(r'\s*(?:else\s+)?if\s+constexpr\s*\(\s*std::is_same_v<'+m[1]+r'\s*,\s*([\w:]+)>\s*\)\s*\{')
        while hit:=branch.match(code,at):
            end=hit.end()
            from cpp23_tokens import LEXEME
            level=1
            for tok in LEXEME.finditer(code,end):
                level+=int(tok[0]=='{')-int(tok[0]=='}')
                if not level:break
            if level:break
            at=tok.end()
            # Bind the same object as the proven type inside the selected branch.
            # Ignore every reference targeting that synthetic declaration.
            yield end,end,' const '+hit[1]+'& '+m[2]+' = __kwon_ref;',range(code.count('\n',0,end)+1,code.count('\n',0,at))

def constrained(file,tu,code,args):
    if any(d.severity>=3 for d in tu.diagnostics):return {}
    edits=list(guards(code))
    if not edits:return {}
    changed=set()
    allowed=set()
    for a,b,repl,lines in sorted(edits,reverse=True):
        changed.add(code.count('\n',0,a))
        allowed.update(lines)
        code=code[:a]+repl+code[b:]
    view=cc.idx.parse(str(file),args=args,unsaved_files=[(str(file),code)],options=513)
    errors=[d.spelling[:110] for d in view.diagnostics if d.severity>=3]
    if errors:
        print('skipped',file.name,errors[:2],flush=True)
        return {}
    groups=defaultdict(set)
    for tok,cur in cc.annotated(view):
        loc=tok.location
        if loc.line-1 not in allowed or loc.line-1 in changed or not cur.referenced:continue
        w=tok.spelling
        col=cc.utf16(cc.line_at(file,loc.line),loc.column,w)
        key=loc.line-1,col,w
        dest=cc.destination(cur.referenced,w,{})
        if col is None or not dest or len(dest)!=3:continue
        if dest[0]==file and (dest[1] in changed or dest[1:]==key[:2]):continue
        groups[key].add(dest)
    return {file:groups}

def analyze(out,files,providers):
    all_hits=defaultdict(lambda:defaultdict(set))
    deps=defaultdict(set)
    symbols=defaultdict(set)
    for f in providers:
        for name in re.findall(r'\b\w+\b',cc.source(f)):symbols[name].add(f)
    for f in files:
        def visit(file,tu,code,args):
            instances=constrained(file,tu,code,args)
            if symbols:cc.instance_references(tu,file,None,instances,symbols)
            includes={file}
            for item in tu.get_includes():
                if not item.include:continue
                path=Path(str(item.include))
                if path in cc.files:includes.add(cc.files[path])
                elif path.is_relative_to(ROOT):includes.add(path)
            for origin,sites in instances.items():
                deps[origin].update(includes)
                for k,v in sites.items():
                    all_hits[origin][k].update(t for t in v if len(t)==3)
            print(relative(f),{p.name:len(v)for p,v in instances.items()},flush=True)
        cc.collect(f,True,True,visitor=visit)
    for origin,hits in all_hits.items():
        ids={origin:0}
        for p in sorted(deps[origin]):ids.setdefault(p,len(ids))
        rows=[]
        for k,v in sorted(hits.items()):
            for p,y,x in sorted(v):
                if p.is_file():rows.append([*k,ids.setdefault(p,len(ids)),y,x])
        doc=dict(inputs=[[str(p),*revision(p)[:2]]for p in ids],rows=rows,
                 digest=hashlib.sha256(cc.source(origin).encode()).hexdigest())
        dst=out/'instances'/(relative(origin)+'.json')
        dst.parent.mkdir(parents=True,exist_ok=True)
        dst.write_text(json.dumps(doc,ensure_ascii=False,separators=(',',':')),encoding='utf8')

def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('name')
    cli.add_argument('--providers',default=r'(?!)')
    cli.add_argument('--consumers',required=True)
    cli.add_argument('--publish',action='store_true')
    a=cli.parse_args()
    out=OUT/a.name
    files=list(sources())
    digest=lambda:{relative(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    manifest=digest()
    if not (out/'manifest.json').exists():
        stage(out,files)
        (out/'manifest.json').write_text(json.dumps(manifest),encoding='utf8')
    assert json.loads((out/'manifest.json').read_bytes())==manifest
    init(out)
    consumers=[p for p in files if re.search(a.consumers,relative(p))]
    providers=[p for p in files if re.search(a.providers,relative(p))]
    if not consumers:raise ValueError('No matching translation unit')
    analyze(out,consumers,providers)
    if not a.publish:return
    if digest()!=manifest:raise ValueError('source changed')
    for p in [*consumers,*providers]:
        name=relative(p)+'.json'
        src=out/'instances'/name
        if not src.is_file():continue
        if not good(p,src):raise ValueError('stale '+name)
        dst=OUT/'instantiated'/name
        dst.parent.mkdir(parents=True,exist_ok=True)
        tmp=dst.with_suffix('.tmp')
        tmp.write_bytes(src.read_bytes())
        os.replace(tmp,dst)
if __name__=='__main__':main()
