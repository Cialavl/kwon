"""Export the scored differences, overload evidence and unscored sites separately."""
from collections import Counter
import csv
import json
from pathlib import Path

from stl_reference import OUT


def load(path):
    return json.loads(path.read_bytes())


def locations(files,points):
    return ' | '.join(f'{files[i]}({ln+1},{col+1})' for i,ln,col in points)


def sheet(name,columns,records):
    with (OUT/name).open('w',encoding='utf-8-sig',newline='') as fp:
        writer = csv.writer(fp)
        writer.writerow(columns)
        writer.writerows(records)


def main():
    manifest = load(OUT/'manifest.json')
    native = load(OUT/'msvc.json')
    totals = load(OUT/'release/counts.json')
    review = load(OUT/'review.json')
    residual = load(OUT/'residual/summary.json')
    if totals['files']!=len(manifest['files']) or native['missing']:
        raise RuntimeError('Incomplete coverage')
    pending,changes,details,files = [],[],[],[]
    cross = Counter()
    no_result = Counter()
    query_counts = Counter()
    for info in manifest['files']:
        name,source = info['name'],info['path']
        doc = load(OUT/'reviewed'/name)
        result = load(OUT/'release'/name)
        counts = Counter()
        if source!=doc['path'] or Path(source).stat().st_mtime_ns!=info['time']:
            raise RuntimeError('SDK source changed '+source)
        for line,col,word,group,expected in doc['rows']:
            counts[group] += 1
            if any(Path(doc['paths'][i])!=Path(source) for i,l,c in expected):
                cross[group] += 1
        for l,c,w,raw,chosen,reason in doc['decisions']:
            changes.append((source,l+1,c+1,w,locations(doc['paths'],raw),
                            locations(doc['paths'],[chosen]),reason))
        for l,c,w,g,exp,actual,status in result['differences']:
            details.append((source,l+1,c+1,w,g,status,locations(result['paths'],exp),
                            locations(result['paths'],actual)))
        log = OUT/'residual'/name
        extra = Counter()
        if log.exists():
            for line,col,word,kind,status,hits in load(log)['rows']:
                extra[status] += 1
                if status=='no_location':
                    no_result[word] += 1
                spelling = (' | '.join(f'{p}({l+1},{c+1})' for p,l,c in hits)
                            if status!='error' else str(hits))
                pending.append((source,line+1,col+1,word,kind,status,spelling))
        query_counts.update(extra)
        files.append((source,info['stats']['identifiers'],counts.total(),counts['macro'],
                      counts['template'],counts['overload'],counts['instantiation'],counts['holdout'],
                      counts['point'],counts['other'],len(result['differences']),extra['no_location'],
                      extra['has_location'],extra['error']))
    if query_counts!=Counter(residual['queried']) or len(changes)!=sum(review['overloads'].values()):
        raise RuntimeError('Incomplete or stale supplemental data')
    base = ['源文件','行','列','标识符']
    sheet('by-file.csv',['文件','标识符数','有对照','宏','模板','重载','实例化事件','留出类型',
                         '光标复查','其他','差异','无对照且无结果','无对照但有结果','异常'],files)
    sheet('failures.csv',base+['类别','状态','预期','实际'],details)
    sheet('overloads.csv',base+['原始候选集','复核目标','依据'],changes)
    sheet('unverified.csv',base+['光标种类','状态','Kwon 返回'],pending)
    sheet('no-location.csv',base+['光标种类'],(row[:5] for row in pending if row[5]=='no_location'))
    total = sum(review['targets'].values())
    correct = sum(row.get('match',0) for row in totals['results'].values())
    if total!=correct+len(details):
        raise RuntimeError('Unexpected site count')
    report = dict(toolset=Path(manifest['vc']).parent.name,files=len(files),
                  public=len(manifest['public']),native=len(native['includes']),
                  identifiers=manifest['summary']['identifiers'],comparable=total,correct=correct,
                  cross_file=cross,results=totals['results'],raw=totals['raw'],overload_review=review['overloads'],
                  unverified=residual,no_location_top=no_result.most_common(20),
                  diagnostics={k:len(v) for k,v in manifest['diagnostics'].items()})
    save = OUT/'summary.json'
    save.write_text(json.dumps(report,indent=2),encoding='utf8')
    print(correct,total,cross.total(),query_counts,no_result.most_common(6))


if __name__=='__main__':
    main()
