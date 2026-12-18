"""Capture real editor AST diagnostics per physical input, including fragments."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor,as_completed
import csv,hashlib,json
from pathlib import Path
from cpp_ast import Parser
from cpp_symbols import Unit
from voc_f12 import OUT,ROOT,relative,sources

BASE=OUT.parent/'voc-ast'


def init():
    global parser
    parser=Parser()


def audit(file):
    raw=file.read_bytes()
    text=raw.decode('utf-8-sig')
    u=Unit(parser.parse(text,file),file)
    return dict(file=relative(file),sha=hashlib.sha256(raw).hexdigest(),
                nodes=sum(1 for n in u.tree.root.walk()),declarations=len(u.declarations),
                diagnostics=u.tree.diagnostics,adaptations=u.tree.adaptations,
                headers=[str(p) for p in u.tree.headers],external=[str(p) for p in u.tree.external_headers])


def run(name,workers,only):
    folder=BASE/name
    folder.mkdir(parents=True,exist_ok=True)
    files=sorted(sources(),key=lambda p:-p.stat().st_size)
    if only:
        wanted=set(only.read_text(encoding='utf-8-sig').splitlines())
        files=[f for f in files if relative(f) in wanted]
    records=[]
    with ProcessPoolExecutor(workers,initializer=init) as pool, (folder/'log.jsonl').open('w',encoding='utf-8') as log:
        for future in as_completed([pool.submit(audit,p) for p in files]):
            row=future.result()
            records.append(row)
            print(json.dumps(row,ensure_ascii=False),file=log,flush=True)
    counts=Counter()
    with (folder/'diagnostics.csv').open('w',encoding='utf-8-sig',newline='') as output:
        writer=csv.writer(output)
        writer.writerow(['file','line','column','category','message','source'])
        for record in sorted(records,key=lambda x:x['file']):
            if not record['diagnostics']:
                continue
            lines=(ROOT/record['file']).read_text(encoding='utf-8-sig').split('\n')
            for d in record['diagnostics']:
                line,col=d['span'][:2]
                counts[d['category']]+=1
                writer.writerow([record['file'],line,col,d['category'],d['message'],lines[line-1][:360] if 0<line<=len(lines) else ''])
    summary=dict(files=len(records),affected=sum(bool(r['diagnostics']) for r in records),counts=counts,
                 nodes=sum(r['nodes'] for r in records),declarations=sum(r['declarations'] for r in records))
    print(summary)
    (folder/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('name')
    cli.add_argument('--jobs',type=int,default=5)
    cli.add_argument('--list',type=Path)
    args=cli.parse_args()
    run(args.name,args.jobs,args.list)
