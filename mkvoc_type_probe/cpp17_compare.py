"""Compare the editor request path with frozen, independently produced reference edges."""
from collections import Counter,defaultdict
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import sys
from time import perf_counter

from cpp17_reference import OUTPUT,ROOT,data
from cpp_ast import Parser
from semantic_server import Project


@lru_cache(maxsize=100000)
def coords(file,offset):
    raw = data(file)
    begin = raw.rfind(b'\n',0,offset)+1
    prefix = raw[begin:offset].decode('utf8')
    if not begin:
        prefix = prefix.removeprefix('\ufeff')
    return raw.count(b'\n',0,offset),len(prefix.encode('utf-16-le'))//2


def request(p,path,line,col):
    hits = p.request(dict(op='definition',path=str(ROOT/path),version=1,line=line,character=col))
    result = []
    for h in hits:
        file = Path(h['path'])
        if file.is_relative_to(ROOT):
            file = file.relative_to(ROOT)
        pos = h['range']['start']
        result.append((file.as_posix(),pos['line'],pos['character']))
    return result


def evaluate(parser,split,label):
    start = perf_counter()
    summary = Counter()
    counts = defaultdict(Counter)
    errors,failed,files = [],{},{}
    dst = OUTPUT/label
    dst.mkdir(exist_ok=True)
    refs = sorted((OUTPUT/'reference').rglob('*.cc.json'))
    manifest = json.loads((OUTPUT/'reference.json').read_bytes())
    if len(refs)!=manifest['files'] or manifest['failed']:
        raise RuntimeError('Incomplete reference corpus')
    digest = sha256()
    for file in refs:
        raw = file.read_bytes()
        case = json.loads(raw)
        if case['split']!=split:
            continue
        digest.update(raw)
        path = case['path']
        assert 'error' not in case and sha256(data(path)).hexdigest()==case['sha256'],path
        current = Counter()
        files[path] = current
        if not case['rows']:
            continue
        project = Project(parser,'')
        try:
            project.change(str(ROOT/path),data(path).decode('utf-8-sig'),1)
        except Exception as e:
            failed[path] = str(e)[:160]
        for off,name,target,dest,kind in case['rows']:
            line,col = coords(path,off)
            try:
                pred = request(project,path,line,col) if path not in failed else []
            except Exception as e:
                failed[path+':'+str(line+1)] = str(e)[:160]
                pred = []
            actual = target,*coords(target,dest)
            status = 'correct' if pred==[actual] else 'miss' if not pred else 'multiple' if len(pred)>1 else 'wrong'
            current[status] += 1
            summary[status] += 1
            for k in (kind,'same' if target==path else 'header'):
                counts[k][status] += 1
            if status!='correct':
                errors.append([path,line+1,col+1,name,kind,target,actual[1]+1,actual[2]+1,pred[:5]])
        if len(files)%20==0:
            print(len(files),path,dict(summary),round(perf_counter()-start,1),flush=True)
    total = sum(summary.values())
    if total!=manifest['counts'][split]:
        raise RuntimeError('Unexpected number of reference positions')
    stats = dict(split=split,digest=digest.hexdigest(),files=len(files),total=total,
                 accuracy=round(100*summary['correct']/total,4),summary=summary,counts=counts,
                 seconds=round(perf_counter()-start,2),exceptions=failed,by_file=files)
    for key,value in (('stats',stats),('errors',errors)):
        (dst/f'{split}-{key}.json').write_text(json.dumps(value,indent=1),encoding='utf8')
    print(split,total,stats['accuracy'],dict(summary),stats['seconds'],'exceptions',len(failed),flush=True)


if __name__=='__main__':
    if len(sys.argv)<3 or not set(sys.argv[2:])<={'dev','holdout'}:
        raise SystemExit('usage: cpp17_compare.py LABEL dev [holdout]')
    with Parser() as parser:
        for split in sys.argv[2:]:
            evaluate(parser,split,sys.argv[1])
