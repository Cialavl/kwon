"""Run Kwon's editor definition requests on the whole source tree. No project build."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
import csv
from functools import lru_cache
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import time
import traceback

from cpp_environment import SNAPSHOT, VOC
from cpp23_tokens import LEXEME, KEYWORDS, ALTERNATIVE
from cpp_ast import Parser
from cpp_navigation import module_range
from cpp_symbols import position
from semantic_server import Project

ROOT = VOC/'code'
OUT = SNAPSHOT/'voc-f12'
EXTENSIONS = {'.h','.hxx','.hpp','.hh','.cpp','.cxx','.cc','.ixx','.cppm','.inc','.inl','.tpp','.ipp','.c'}
SKIP = {'.vs','.git','out','btest','build'}
KEYS = KEYWORDS.union(ALTERNATIVE)
MODULE = re.compile(r'(?m)^[ \t]*(export\s+)?(import|module)\s+([\w.:]+)[ \t]*;')
DIRECTIVE = re.compile(r'(?m)^[ \t]*#.*(?:\\\n.*)*')
project = None


def sources():
    for folder,dirs,files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP]
        for name in files:
            path = Path(folder)/name
            if path.suffix.lower() in EXTENSIONS:
                yield path


def init():
    global project
    project = Project(Parser(),'original')


def relative(path):
    try:
        return Path(path).relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def sites(u):
    text = u.tree.text
    directives = {m.start() for m in DIRECTIVE.finditer(text)}
    modules = {m.start(3):(m.end(3),m[3],m[2]=='module' and bool(m[1])) for m in MODULE.finditer(text)}
    for name,n,decl in u.module_sites:
        a,b = module_range(n)
        if text[a:a+1]==':':
            # The identifier follows the colon. Verify the full logical name.
            a+=1
            while a<b and text[a].isspace():a+=1
        modules[a] = b,name,decl and 'export' in n.text.split('module',1)[0]
    end = 0
    for token in LEXEME.finditer(text):
        a = token.start()
        if a<end or token.lastgroup!='name':
            continue
        name = token[0]
        if a in modules:
            end,name,decl = modules[a]
            yield a,name,'decl' if decl else 'module'
            continue
        if name in KEYS or name in ('module','import','override','final') and a not in u.declarations and (
                name in ('override','final') or re.match(r'\s*[\w;:<>"]',text[token.end():token.end()+12])):
            continue
        start = text.rfind('\n',0,a)+1
        decl = u.declarations.get(a)
        if start in directives:
            role = 'directive'
        elif decl:
            role = ('function' if decl.kind=='function' and decl.node.kind!='FunctionDefinition'
                    else 'body' if decl.kind=='function' else 'decl')
        else:
            prefix = text[max(0,a-64):a].rstrip()
            if prefix.endswith(('.','->')):
                role = 'member'
            elif re.search(r'\bstd\s*::$',prefix) or name=='std':
                role = 'std'
            elif prefix.endswith('::') or text[token.end():token.end()+2]=='::':
                role = 'qualified'
            else:
                role = 'name'
        yield a,name,role


@lru_cache(maxsize=2048)
def lines(path):
    return Path(path).read_text(encoding='utf-8-sig',errors='replace').split('\n')


def target(hit,word):
    file = hit['path']
    if 'range' in hit:
        pos = hit['range']['start']
        line,col = pos['line'],pos['character']
    else:
        line,col = hit['line'],hit['byte']
    try:
        if line<0 or col<0:
            raise IndexError('invalid source location')
        src = lines(file)[line]
        if 'range' not in hit:
            col = len(src.encode()[:col].decode().encode('utf-16-le'))//2
        tail = src.encode('utf-16-le')[col*2:].decode('utf-16-le')
        label = hit.get('expansion') or word
        valid = tail.startswith(label) and not re.match(r'\w',tail[len(label):])
    except (OSError,IndexError,UnicodeError):
        valid = False
    return relative(file),line+1,col+1,valid


def run_one(file,out):
    started = time.monotonic()
    raw = file.read_bytes()
    src = raw.decode('utf-8-sig').replace('\r\n','\n')
    path = str(file)
    name = relative(file)
    rows = []
    errors = []
    declarations = []
    origins = []
    try:
        u = project.change(path,src,1)
        diagnostics = len(u.tree.diagnostics)
        for a,word,role in sites(u):
            pos = position(u.tree,a)
            line,col = pos['line']+1,pos['character']+1
            hits = []
            if role in ('directive','decl'):
                status = 'skip'
            else:
                try:
                    found = project.request(dict(op='definition',path=path,version=1,**pos)) or ()
                    hits = list(dict.fromkeys(target(x,word) for x in found))
                    if found and found[0].get('origin'):
                        origins.append([line,col,word,found[0]['origin'],found[0].get('expansion')])
                    if not hits:
                        status = 'miss'
                    elif all(h[:3]==(name,line,col) for h in hits):
                        status = 'self'
                    elif not all(h[-1] for h in hits):
                        status = 'check'
                    elif len(hits)==1 and found[0].get('expansion'):
                        status = 'expansion'
                    else:
                        status = 'single' if len(hits)==1 else 'multi'
                except Exception:
                    status = 'error'
                    if len(errors)<5:
                        errors.append([line,col,word,traceback.format_exc()])
            rows.append((line,col,word,role,status,hits))
    finally:
        project.close(path)
    info = dict(file=name,sha=hashlib.sha256(raw).hexdigest(),lines=len(src.splitlines()),
                diagnostics=diagnostics,errors=errors,seconds=round(time.monotonic()-started,3),
                declarations=declarations,rows=rows,origins=origins)
    dst = out/(name+'.json.gz')
    dst.parent.mkdir(parents=True,exist_ok=True)
    with gzip.open(dst,'wt',encoding='utf-8',compresslevel=2) as f:
        json.dump(info,f,ensure_ascii=False,separators=(',',':'))
    return name,len(rows),info['seconds'],len(errors)


def data(out):
    for path in sorted(out.rglob('*.json.gz')):
        with gzip.open(path,'rt',encoding='utf-8') as src:
            info = json.load(src)
            # Recheck saved locations against actual files, including older runs.
            for row in info['rows']:
                if row[4]!='check':
                    continue
                for hit in row[5]:
                    try:
                        line = lines(str(ROOT/hit[0]))[hit[1]-1]
                        tail = line.encode('utf-16-le')[(hit[2]-1)*2:].decode('utf-16-le')
                        hit[-1] = tail.startswith(row[2]) and not re.match(r'\w',tail[len(row[2]):])
                    except (OSError,IndexError,UnicodeError):
                        hit[-1] = False
                if all(h[-1] for h in row[5]):
                    row[4] = 'single' if len(row[5])==1 else 'multi'
            yield info


def report(out):
    counters = {}
    missing = Counter()
    total = Counter()
    files = []
    with (out/'issues.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['file','line','column_utf16','identifier','kind','status','targets'])
        for info in data(out):
            files.append({k:v for k,v in info.items() if k!='rows'})
            for line,col,word,role,status,hits in info['rows']:
                counters.setdefault(role,Counter())[status]+=1
                if role not in ('decl','directive','function','body'):
                    total[status]+=1
                    if status in ('miss','self','error'):
                        missing[word]+=1
                if status not in ('skip','single'):
                    writer.writerow([info['file'],line,col,word,role,status,json.dumps(hits,ensure_ascii=False)])
    summary = dict(purpose='functional',files=len(files),lines=sum(f['lines'] for f in files),
                   refs=total,by_kind=counters,missing=missing.most_common(),sources=files)
    (out/'report.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(summary['files'],summary['lines'],total,missing.most_common(18))
    for k,v in sorted(counters.items()):
        print(k,v)


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('run')
    cli.add_argument('--jobs',type=int,default=5)
    cli.add_argument('--only',default='')
    cli.add_argument('--report',action='store_true')
    cli.add_argument('--resume',action='store_true')
    cli.add_argument('--current',action='store_true',help='Require a fresh full scan and verify the current checkout (default for full runs)')
    args = cli.parse_args()
    if not (args.only or args.resume):args.current=True
    out = OUT/args.run
    out.mkdir(exist_ok=True,parents=True)
    if not args.report:
        files = [p for p in sources() if re.search(args.only,relative(p))]
        files.sort(key=lambda p:(p.name!='commands.cpp',-p.stat().st_size))
        if args.current:
            if args.resume or args.only or any(out.rglob('*.json.gz')):
                cli.error('--current requires a new full run')
            manifest={relative(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
            (out/'start-sha256.json').write_text(json.dumps(manifest),encoding='utf8')
        if args.resume:
            files = [p for p in files if not (out/(relative(p)+'.json.gz')).exists()]
        start = time.monotonic()
        print('scanning',len(files),'files',flush=True)
        with ProcessPoolExecutor(args.jobs,initializer=init) as pool, (out/'log.txt').open('a',encoding='utf-8') as log:
            jobs = {pool.submit(run_one,p,out):p for p in files}
            for i,future in enumerate(as_completed(jobs),1):
                try:
                    result = future.result()
                    print(i,*result,file=log,flush=True)
                except Exception:
                    print('FAILED',jobs[future],file=log,flush=True)
                    traceback.print_exc(file=log)
                if i%50==0 or i==1:
                    print(i,round(time.monotonic()-start,1),flush=True)
        if args.current:
            after={relative(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources()}
            if (manifest!=after or len(list(out.rglob('*.json.gz')))!=len(manifest) or
                    any(manifest[i['file']]!=i['sha'] for i in data(out))):
                raise RuntimeError('Changed inputs or missing translation units')
            (out/'manifest-sha256.json').write_text(json.dumps(after),encoding='utf8')
    report(out)


if __name__=='__main__':
    main()
