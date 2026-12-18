"""Add semantic roles to exact, versioned Clang locations. Never use spelling alone."""
from collections import Counter,defaultdict
from concurrent.futures import ProcessPoolExecutor,as_completed
from pathlib import Path
import argparse,json,hashlib,re
import voc_clang as cc
from voc_f12 import ROOT,OUT,relative,sources


def spelling(file):
    return json.loads((cc.CACHE/(relative(file)+'.json')).read_bytes())


def cursor_kind(ref):
    kinds = {2:'struct',3:'struct',4:'class',5:'enum',6:'property',7:'enumMember',
             8:'function',9:'variable',10:'parameter',20:'type',21:'method',22:'namespace',
             24:'class',25:'method',26:'method',27:'typeParameter',28:'typeParameter',
             29:'typeParameter',30:'function',31:'class',32:'class',33:'namespace',
             36:'type',601:'type',604:'interface',501:'macro'}
    if ref._kind_id in (31,32) and ref.type.spelling.startswith('struct '):
        return 'struct'
    if ref._kind_id==30 and ref.semantic_parent and ref.semantic_parent._kind_id in (2,3,4,31,32):
        return 'method'
    return kinds.get(ref._kind_id)


def roles(file,tu,code,args):
    known = spelling(file)
    if known['digest']!=hashlib.sha256(cc.source(file).encode()).hexdigest():
        raise ValueError('Outdated source '+str(file))
    paths = [Path(p) for p,ns,size in known['inputs']]
    wanted = {(l,c,w):(paths[k],row,col) for l,c,w,k,row,col,*args in known['rows']}
    result = defaultdict(set)
    for tok,cursor in cc.annotated(tu):
        loc = tok.location
        word = tok.spelling
        col = cc.utf16(cc.line_at(file,loc.line),loc.column,word)
        target = wanted.get((loc.line-1,col,word))
        if not target:
            continue
        ref = cursor.referenced
        if not ref or ref.spelling!=word:
            ref = cc.ci.Cursor.from_location(tu,loc).referenced
        if not ref or ref.spelling!=word:
            continue
        key = (*target,word)
        if key in result:
            continue
        dest = cc.destination(ref,word,{})
        if not dest or dest[:3]!=target:
            continue
        kind = cursor_kind(ref)
        if kind:
            result[key].add(kind)
    return dict(result)


def declaration_roles(file,tu,code,args,selected=None):
    """Look up the spelling site directly if the reference is a using, a
    macro argument or a member of a dependent expression."""
    doc = spelling(file)
    if doc['digest']!=hashlib.sha256(cc.source(file).encode()).hexdigest():
        raise ValueError('Outdated source '+str(file))
    copies = {v:k for k,v in cc.files.items()}
    result = defaultdict(set)
    seen = set()
    for l,c,word,k,row,col,*rest in doc['rows']:
        if selected is not None and l+1 not in selected:
            continue
        path,ns,size = doc['inputs'][k]
        path = Path(path)
        if path.is_relative_to(ROOT) and path!=file:
            continue
        key = path,row,col,word
        if key in seen:
            continue
        seen.add(key)
        text = cc.line_at(path,row+1)
        if path==file and not ('(' in text and ')' in text):
            continue
        target = copies.get(path,path)
        prefix = text.encode('utf-16-le')[:col*2].decode('utf-16-le')
        if not text.startswith(word,len(prefix)):
            continue
        if re.fullmatch(r'\s*#\s*define\s+',prefix):
            kind = 'macro'
        else:
            try:
                loc = tu.get_location(str(target),(row+1+int(target!=path),len(prefix.encode())+1))
                item = cc.ci.Cursor.from_location(tu,loc)
            except (ValueError,AssertionError):
                continue
            if item and item._kind_id in (2,3,4,31,32) and item.spelling!=word:
                # clang_getCursor can return the template owner for a child
                # loaded from a PCH. Never choose an overload by name alone.
                item = next((m for m in item.get_children() if m.spelling==word
                             and m.location.line==loc.line and m.location.column==loc.column
                             and str(m.location.file)==str(loc.file)),None)
            if not item or item.spelling!=word:
                continue
            kind = cursor_kind(item)
            if (item._kind_id==1 and re.search(r'\bconstexpr\b',prefix)
                    and re.match(r'\s*(?:<[^;()]+>)?\s*=(?!=)',text[len(prefix)+len(word):])):
                kind = 'variable'
        if not kind or path==file and kind!='parameter':
            continue
        if (path.stat().st_mtime_ns,path.stat().st_size)!=(ns,size):
            continue
        result[key].add(kind)
    return dict(result)


def conditional_roles(file,tu,code,args):
    result = defaultdict(set)
    for view,selected in cc.contexts(tu,file,code,args,cc.skipped(tu,file)):
        for key,kinds in declaration_roles(file,view,code,args,selected).items():
            result[key].update(kinds)
    return dict(result)


def plan():
    # A declaration shared by hundreds of translation units only needs one
    # verified sample. Prefer clean projections, with the largest coverage.
    work = {}
    freq = Counter()
    for file in sources():
        doc = spelling(file)
        paths = [Path(p) for p,ns,size in doc['inputs']]
        targets = set()
        for l,c,w,k,row,col,*extra in doc['rows']:
            if paths[k].is_relative_to(ROOT):
                continue
            key = paths[k],row,col,w
            targets.add(key)
            freq[key]+=1
        if targets:
            work[file] = (targets,bool(doc['errors']))
    remaining = set(freq)
    while remaining and work:
        def score(file):
            targets,bad = work[file]
            return sum(freq[k] for k in targets&remaining)/(2 if bad else 1)
        best = max(work,key=score)
        fresh = work.pop(best)[0]&remaining
        if not fresh:
            break
        remaining.difference_update(fresh)
        yield best


def publish(rows,extend=False):
    headers = {}
    file = OUT/'external-kinds.json'
    if extend and file.is_file():
        headers = {Path(name):data for name,data in json.loads(file.read_bytes()).items()}
    known = {(path,l,c,w) for path,(_,_,items) in headers.items() for l,c,w,_ in items}
    for (path,line,col,word),kinds in rows.items():
        if len(kinds)!=1 or (path,line,col,word) in known or path.is_relative_to(ROOT) and not extend:
            continue
        if path not in headers:
            state = path.stat()
            headers[path] = [state.st_mtime_ns,state.st_size,[]]
        headers[path][2].append((line,col,word,next(iter(kinds))))
    tmp = file.with_suffix('.tmp')
    tmp.write_text(json.dumps({str(k):v for k,v in headers.items()},separators=(',',':')),encoding='utf8')
    tmp.replace(file)
    return len(headers),sum(len(row[2]) for row in headers.values())


if __name__=='__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('--jobs',type=int,default=4)
    cli.add_argument('--refine-files',type=Path,help='Source paths only, one per line relative to code/')
    cli.add_argument('--branches',action='store_true')
    args=cli.parse_args()
    refine=bool(args.refine_files)
    if refine:
        wanted=set(args.refine_files.read_text(encoding='utf-8-sig').splitlines())
        todo=[f for f in sources() if relative(f) in wanted]
    else:
        todo=list(plan())
    print('Translation units',len(todo),flush=True)
    result = defaultdict(set)
    with ProcessPoolExecutor(args.jobs,initializer=cc.init) as pool,(OUT/'kinds.log').open('w',encoding='utf8') as log:
        visitor = (conditional_roles if args.branches else declaration_roles) if refine else roles
        jobs = {pool.submit(cc.collect,f,True,True,visitor=visitor):f for f in todo}
        for i,job in enumerate(as_completed(jobs),1):
            for site,kinds in job.result().items():
                result[site].update(kinds)
            if not refine and (i%10==0 or i==len(jobs)):
                print(i,len(jobs),publish(result),file=log,flush=True)
    print('Files, roles',publish(result,refine))
