"""Independent clangd navigation audit over a mapped, offline MSVC header unit."""
from collections import Counter,defaultdict
import hashlib
import json
from pathlib import Path
import re
import time
from urllib.parse import unquote,urlsplit

from cpp_clang_api import LLVM
from cpp_clangd_client import Client
from stl_reference import OUT,FLAGS,profile,source,save,VC,SPECIAL

ROOT = OUT/'audit'


def frozen():
    sites = defaultdict(list)
    for file in sorted((OUT/'residual').glob('[0-9]*.json')):
        data = json.loads(file.read_bytes())
        sites[Path(data['path'])] = data['rows']
    assert sum(map(len,sites.values()))==20645
    return sites


def merge(folder):
    code = source()
    tu,errors = profile(code)
    if errors:
        raise ValueError(errors[:4])
    stack = [[OUT/'all.cpp',{}]]
    for inc in tu.get_includes():
        while len(stack)>inc.depth:
            stack.pop()
        item = [Path(str(inc.include)),{}]
        stack[-1][1][inc.location.line-1] = item
        stack.append(item)
    body = ['static_assert(true);']
    positions = [(None,None)]
    def emit(path,children):
        lines = (code if path==OUT/'all.cpp' else path.read_text(encoding='utf-8-sig',errors='replace')).split('\n')
        for i,line in enumerate(lines):
            if i in children:
                emit(*children[i])
            elif not re.match(r'^\s*#\s*(?:include\b|pragma\s+once)',line):
                body.append(line)
                positions.append((path,i))
    emit(*stack[0])
    file = folder/'merged.cpp'
    file.write_text('\n'.join(body)+'\n',encoding='utf8',newline='\n')
    return file,positions




def check(name='merged',limit=0,header=None,*,selected=None,keep_self=False):
    folder = ROOT/name
    folder.mkdir(exist_ok=True,parents=True)
    if header:
        path = folder/'source.cpp'
        path.write_bytes(header.read_bytes())
        positions = [(header,i) for i in range(len(path.read_bytes().split(b'\n')))]
    else:
        path,positions = merge(folder)
    tool = LLVM/'bin/clang++.exe'
    checked = header is not None or name.startswith('assert-') or keep_self
    extra = ['-D_ENABLE_STL_INTERNAL_CHECK=1'] if checked else []
    save(folder/'compile_commands.json',[dict(file=str(path),directory=str(folder),arguments=[
        str(tool),*FLAGS,*extra,'-Wno-pragma-once-outside-header',str(path)])])
    sites = frozen()
    reverse = {(p,l):n for n,(p,l) in reversed(list(enumerate(positions)))}
    queries = [(p,r,reverse[p,r[0]]) for p,rows in sites.items() for r in rows if (p,r[0]) in reverse]
    if selected is not None:
        queries = [(p,r,l) for p,r,l in queries if (p,*r[:3]) in selected]
    if limit<0:
        queries = queries[int(name.rsplit('-',1)[1])::-limit]
        limit = 0
    if limit:
        queries = queries[::max(1,len(queries)//limit)]
    start = time.monotonic()
    client = Client(folder)
    try:
        errors = client.open(path)
        save(folder/'diagnostics.json',errors)
        print(len(queries),'queries',len(errors),'errors',round(time.monotonic()-start,2),flush=True)
        for e in errors[:4]:
            print(e['range']['start'],e['message'][:170],flush=True)
        uri = path.as_uri()
        tally = Counter()
        dests = defaultdict(list)
        with (folder/'links.jsonl').open('w',encoding='utf8') as output:
            for i in range(0,len(queries),16):
                pending = []
                for p,r,line in queries[i:i+16]:
                    params = dict(textDocument=dict(uri=uri),position=dict(line=line,character=r[1]+len(r[2])//2))
                    pending.append((p,r,client.send('textDocument/definition',params,True),
                                    client.send('textDocument/symbolInfo',params,True) if checked else None))
                for p,r,n,s in pending:
                    points = []
                    for hit in client.result(n) or []:
                        pt = hit['range']['start']
                        if hit['uri'].lower()==uri.lower():
                            dst,l = positions[pt['line']]
                        else:
                            dst = Path(unquote(urlsplit(hit['uri']).path).lstrip('/'))
                            l = pt['line']
                        if dst and (keep_self or (dst,l,pt['character'])!=(p,r[0],r[1])):
                            points.append([str(dst),l,pt['character']])
                    tally[r[3],bool(points)] += 1
                    row = [str(p),*r[:4],points]
                    if s:
                        row.append([(item.get('name'),item.get('usr')) for item in client.result(s) or []])
                    output.write(json.dumps(row)+'\n')
                if i%1024==0:
                    output.flush()
                    print(i,sum(n for (_,valid),n in tally.items() if valid),round(time.monotonic()-start,1),flush=True)
        print(tally.most_common(12),time.monotonic()-start)
    finally:
        client.close()


if __name__=='__main__':
    import sys
    if len(sys.argv)>1 and sys.argv[1]=='special':
        for h in SPECIAL:
            check('single-'+h,header=VC/h)
    elif len(sys.argv)>1 and sys.argv[1] in ('full','assert'):
        from concurrent.futures import ProcessPoolExecutor
        count = int(sys.argv[2])
        with ProcessPoolExecutor(max_workers=count) as pool:
            tasks = [pool.submit(check,sys.argv[1]+'-'+str(i),-count) for i in range(count)]
            for t in tasks:
                t.result()
    else:
        check(*([sys.argv[1],int(sys.argv[2])] if len(sys.argv)>1 else []))
