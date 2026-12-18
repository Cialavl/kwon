"""Summarize branch evidence separately from symbol resolution. Do not modify F12 answers."""
from opencv_build_scope import *
from cpp_build_activity import disabled_lines

STATES=('outside','enabled','disabled','varies','control','unknown')
CONTROL=re.compile(r'^\s*#\s*(?:if|ifdef|ifndef|elif|elifdef|elifndef|else|endif)\b')

def classify(lines,records):
    if not records:return ['outside']*len(lines)
    count=sum(records.values())
    on=[0]*len(lines)
    good=0
    for raw,weight in records.items():
        if raw is None:continue
        good+=weight
        for line in disabled_lines(json.loads(raw)):
            if 0<=line<len(lines):on[line]+=weight
    state=[]
    continuation=False
    for i,s in enumerate(lines):
        boundary=continuation or CONTROL.match(s)
        continuation=bool(boundary and s.rstrip().endswith('\\'))
        if boundary:entry='control'
        elif 0<on[i]<good:entry='varies'
        elif good!=count:entry='unknown'
        elif on[i]==0:entry='enabled'
        else:entry='disabled'
        state.append(entry)
    return state

def main(prefix='activity'):
    db=connect()
    data=scope()
    if data.execute('select digest from version').fetchone()!=(fingerprint(),):
        raise ValueError('Different activity inputs')
    if db.execute('select build from identity').fetchone()!=(seal(),):raise ValueError('Changed source')
    files=db.execute('select id,path,sha,n from files order by path').fetchall()
    plan=commands({SRC/name:f for f,name,_,_ in files})
    if {i for i, in data.execute('select id from units')}!={i for i,_,_ in plan}:raise ValueError('Incomplete scan')
    mains=Counter(relative(r['file']) for _,r,_ in plan)
    cells=Counter()
    categories=Counter()
    mismatches=Counter()
    old=defaultdict(Counter)
    with (HOME/'kwon1-review.csv').open(encoding='utf-8-sig',newline='') as csv_file:
        issues=defaultdict(list)
        for row in csv.DictReader(csv_file):issues[row['path']].append(row)
    with (HOME/f'{prefix}-files.csv').open('w',encoding='utf-8-sig',newline='') as f,\
         (HOME/f'{prefix}-lines.csv').open('w',encoding='utf-8-sig',newline='') as regions,\
         (HOME/f'{prefix}-review.csv').open('w',encoding='utf-8-sig',newline='') as earlier:
        write=csv.writer(f)
        ranges=csv.writer(regions)
        matches=csv.writer(earlier)
        write.writerow(('path','role','commands','contexts','targets',*STATES))
        ranges.writerow(('path','first','last','state'))
        matches.writerow(('path','line','col','word','previous_review','build_state','reference','actual'))
        for fid,name,checksum,n in files:
            text=read(SRC/name,checksum)
            rows=data.execute('''select target,skipped,views from observations join units on unit=id
                                 left join instances using(unit,file) where msvc and file=?''',(fid,)).fetchall()
            counts=Counter()
            for _,raw,views in rows:
                if views:counts.update(json.dumps(s) for s in json.loads(views))
                else:counts[raw]+=1
            category='source' if mains[name] else 'included' if rows else 'outside'
            categories[category]+=1
            lines=text.split('\n')
            if not lines[-1]:lines.pop()
            state=classify(lines,counts)
            first=0
            for j in range(1,len(state)+1):
                if j==len(state) or state[j]!=state[first]:
                    if j>first:ranges.writerow((name,first+1,j,state[first]))
                    first=j
            tally=Counter()
            for line,number in db.execute('select line,count(*) from sites where file=? group by line',(fid,)):
                tally[state[line-1]]+=number
            if sum(tally.values())!=n:raise ValueError(name)
            if mains[name]==1:
                # Cross-check the active/inactive split against the earlier full TU run.
                for line,ev,number in db.execute("""select line,state,count(*) from sites s cross join results r
                     on s.id=r.site and r.label='llvm1' where file=? and state in ('inactive','ref')
                     group by line,state""",(fid,)):
                    group=state[line-1]
                    if (ev=='inactive' and group=='enabled') or (ev=='ref' and group=='disabled'):
                        mismatches[ev]+=number
            for r in issues[name]:
                group=state[int(r['line'])-1]
                old[r['review']][group]+=1
                matches.writerow([name,r['line'],r['col'],r['word'],r['review'],group,r['reference'],r['actual']])
            cells.update(tally)
            write.writerow([name,category,mains[name],len(rows),'|'.join(sorted(set(t for t,_,_ in rows))),
                            *(tally[t] for t in STATES)])
    stats=dict(files=categories,units=len(plan),positions=cells,old_review=old,conflicts=mismatches,
               contexts=data.execute('select count(*) from observations where msvc').fetchone()[0],
               unknown=data.execute('''select count(*) from observations left join instances using(unit,file)
                                       where msvc and skipped is null and views is null''').fetchone()[0],
               extra=data.execute('select count(*) from observations where not msvc').fetchone()[0],
               errors=data.execute('select count(*) from units where errors is not null').fetchone()[0])
    assert sum(cells.values())==sum(r[3] for r in files)
    print(json.dumps(stats))
    (HOME/f'{prefix}-summary.json').write_text(json.dumps(stats,indent=2),encoding='utf8')

if __name__=='__main__':
    import argparse
    cli=argparse.ArgumentParser()
    cli.add_argument('--prefix',default='activity')
    main(cli.parse_args().prefix)
