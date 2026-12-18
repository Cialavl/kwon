"""Compare Kwon include navigation on the snapshot and two isolated profiles."""
import argparse,csv,hashlib,time
from collections import Counter,defaultdict
from types import SimpleNamespace
from pathlib import Path
from opencv_inputs import SRC,DB,OUT,save,inputs,source_dirs
from cpp_environment import environment,extract
from cpp_dependencies import _LEX
from dataclasses import replace
from cpp_header_index import INCLUDE,include_at

def main(control):
    x=inputs(control)
    stem='includes' if control else 'source-includes'
    root=Path(x['source'])
    expected=defaultdict(list)
    for row in x['files']:
        if 'include/opencv2/' in row['path']:
            expected['opencv2/'+row['path'].split('include/opencv2/',1)[1]].append(row['path'])
    # Source-only heuristic measured separately. No installed OpenCV, no DB.
    dirs=source_dirs(root)
    simple=replace(environment(root/'probe.cpp'),includes=dirs)
    configured=extract(x['arguments'],SRC,DB) if control else None
    scenarios=['default','source_dirs']+(['configured'] if control else [])
    counts={k:Counter() for k in scenarios}
    names=Counter()
    took=time.perf_counter()
    with (OUT/f'{stem}.csv').open('w',encoding='utf-8-sig',newline='') as f:
        out=csv.writer(f)
        out.writerow(['path','line','include','target',*[s for k in scenarios for s in (k,k+'_path')]])
        for row in x['files']:
            p=root/row['path']
            data=p.read_bytes()
            if hashlib.sha256(data).hexdigest()!=row['sha256']:raise ValueError(p)
            text=data.decode('utf-8-sig')
            raw=environment(p)
            if raw.build:raise ValueError(raw.build)
            us=[SimpleNamespace(path=str(base/row['path']),tree=SimpleNamespace(text=text),compile_profile=profile)
                for base,profile in [(root,raw),(root,simple)]+([(SRC,configured)] if control else [])]
            if 'opencv2/' not in text:continue
            for token in _LEX.finditer(text):
                if token['pp']!='include':continue
                pos=token.start()
                m=INCLUDE.match(token[0])
                if not m:continue
                i=text.count('\n',0,pos)+1
                name=m[1] or m[2]
                if not name.startswith('opencv2/'):continue
                targets=expected.get(name,[])
                if len(targets)!=1:names[name]+=1
                result=[row['path'],i,name,'|'.join(targets)]
                for key,unit,base in zip(scenarios,us,[root,root,SRC]):
                    hits=[Path(h['path']) for h in include_at(unit,pos+m.start(1 if m[1] else 2)+1) or []]
                    if len(targets)!=1:status='unverified_hit' if hits else 'unverified_miss'
                    elif hits==[base/targets[0]]:status='exact'
                    else:status='different' if hits else 'missing'
                    counts[key][status]+=1
                    result.extend([status,'|'.join(map(str,hits))])
                out.writerow(result)
    report=dict(snapshot=x['digest'],measured_s=round(time.perf_counter()-took,3),profiles=counts,
                source_include_dirs=len(dirs),unverified=dict(names.most_common()))
    save(OUT/f'{stem}.json',report)
    print(counts,names.most_common(8))

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--configured',action='store_true')
    main(cli.parse_args().configured)
