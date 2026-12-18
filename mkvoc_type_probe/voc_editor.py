"""Full editor audit. Use the same Project entry points as the VS Code host."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor,as_completed
from pathlib import Path
import argparse,csv,gzip,hashlib,json,time,traceback
import voc_f12 as voc
from cpp23_tokens import LEXEME
from cpp_symbols import at_utf16,position

OUT = voc.OUT.parent/'voc-editor'


def scan(file,folder,baseline):
    project = voc.project
    before = time.perf_counter()
    path = str(file)
    raw = file.read_bytes()
    text = raw.decode('utf-8-sig').replace('\r\n','\n')
    u = project.change(path,text,1)
    opened = time.perf_counter()
    req = dict(path=path,version=1,line=0,character=0)
    outline = [] if baseline else project.request(dict(op='outline',**req))
    parsed = time.perf_counter()
    tokens = project.request(dict(op='tokens',**req))
    done = time.perf_counter()
    timing = [round((b-a)*1000,2) for a,b in [(before,opened),(opened,parsed),(parsed,done)]]
    words = {m.start():m[0] for m in LEXEME.finditer(text) if m.lastgroup=='name'}
    issues,marks,seen = [],{},set()
    stop = 0
    for line,col,size,kind,mods in tokens:
        start = at_utf16(u.tree,line,col)
        word = words.get(start,'')
        if not word or start<stop or len(word.encode('utf-16-le'))!=size*2:
            issues.append(('token',line+1,col+1,word,kind))
        stop = start+len(word)
        marks[start] = kind

    def offset(p):
        return at_utf16(u.tree,p['line'],p['character'])

    def visit(rows,parent,lo,hi):
        prev = lo
        for item in rows:
            a,b = map(offset,(item['range']['start'],item['range']['end']))
            x,y = map(offset,(item['selectionRange']['start'],item['selectionRange']['end']))
            sel = text[x:y]
            where = position(u.tree,x)
            def issue(reason):
                issues.append((reason,where['line']+1,where['character']+1,sel,item['name']))
            if not (lo<=a<=x<y<=b<=hi and sel.strip() and sel in item['name']):
                issue('range')
            if x in seen or x<prev:
                issue('order')
            # For an unnamed namespace selectionRange is the keyword,
            # which stays with the VS Code syntax grammar.
            if sel.isidentifier() and x not in marks and item['kind']!='Module' and item['name']!='('+sel+')':
                issue('outline-token')
            if parent in ('Function','Method','Constructor','Field','Variable','Constant'):
                issue('local')
            seen.add(x)
            prev = x
            visit(item['children'],item['kind'],a,b)

    visit(outline,None,0,len(text))
    decls = []
    for start,s in u.declarations.items():
        if s.kind=='module' or words.get(start)!=s.name:
            continue
        p = position(u.tree,start)
        decls.append((p['line']+1,p['character']+1,s.name,s.kind,marks.get(start)))
        if start not in marks:
            issues.append(('decl-color',p['line']+1,p['character']+1,s.name,s.kind))
        if not baseline and s.kind not in ('template','type parameter','parameter','capture') and start not in seen:
            from cpp_symbols import ancestry
            if not any(n.kind in ('FunctionDefinition','LambdaExpression','CompoundStatement',
                                  'ParameterDeclaration','RequiresExpression','FunctionDeclaratorChunk')
                       for n in ancestry(s.node.parent)):
                issues.append(('decl-outline',p['line']+1,p['character']+1,s.name,s.kind))
    project.close(path)
    info = dict(file=voc.relative(file),sha=hashlib.sha256(raw).hexdigest(),ms=timing,
                diagnostics=len(u.tree.diagnostics),decls=decls,tokens=tokens,
                outline=outline,count=len(seen),issues=issues)
    dest = folder/(info['file']+'.json.gz')
    dest.parent.mkdir(parents=True,exist_ok=True)
    with gzip.open(dest,'wt',encoding='utf-8',compresslevel=1) as stream:
        json.dump(info,stream,ensure_ascii=False,separators=(',',':'))
    return info['file'],len(tokens),len(seen),len(issues),timing


def read(path):
    with gzip.open(path,'rt',encoding='utf-8') as stream:
        return json.load(stream)


def report(folder,reference_run):
    files = sorted(voc.sources())
    decls = {}
    for f in files:
        name = voc.relative(f)
        data = read(folder/(name+'.json.gz'))
        if data['sha']!=hashlib.sha256(f.read_bytes()).hexdigest():
            raise ValueError('Source changed '+name)
        for line,col,w,kind,mark in data['decls']:
            decls[name,line,col] = (w,kind,mark)
    counts,issues,kinds,reference = Counter(),Counter(),Counter(),Counter()
    coverage = Counter()
    times = []
    with (folder/'uncolored.csv').open('w',encoding='utf-8-sig',newline='') as missing, \
         (folder/'issues.csv').open('w',encoding='utf-8-sig',newline='') as o, \
         (folder/'references.csv').open('w',encoding='utf-8-sig',newline='') as r, \
         (folder/'files.csv').open('w',encoding='utf-8-sig',newline='') as s:
        errors,refs,stats = csv.writer(o),csv.writer(r),csv.writer(s)
        gaps = csv.writer(missing)
        gaps.writerow(['file','line','column','word','role','target','target_line'])
        errors.writerow(['file','issue','line','column','word','detail'])
        refs.writerow(['file','line','column','word','role','actual','expected','target','row'])
        stats.writerow(['file','tokens','outline','issues','diagnostics','open_ms','outline_ms','tokens_ms'])
        for file in files:
            name = voc.relative(file)
            data = read(folder/(name+'.json.gz'))
            times.append(data['ms'])
            marks = {(l+1,c+1):k for l,c,n,k,m in data['tokens']}
            declarations = {(l+1,c+1) for l,c,n,k,m in data['tokens'] if m&1}
            kinds.update(marks.values())
            counts.update(files=1,tokens=len(marks),outline=data['count'],declarations=len(data['decls']),
                          diagnostic_files=int(bool(data['diagnostics'])))
            stats.writerow([name,len(marks),data['count'],len(data['issues']),data['diagnostics'],*data['ms']])
            for issue in data['issues']:
                errors.writerow([name,*issue])
                issues[issue[0]]+=1
            previous = voc.OUT/reference_run/(name+'.json.gz')
            if not previous.is_file() or (old:=read(previous))['sha']!=data['sha']:
                reference['changed_files']+=1
                continue
            for l,c,w,role,status,hits in old['rows']:
                if status!='single' or role in ('body','function','module') or (name,l,c) in decls:
                    continue
                dest,line,col,valid = hits[0]
                actual = marks.get((l,c))
                group = 'external' if Path(dest).is_absolute() else 'project'
                coverage[group+'_colored' if actual else group+'_missing']+=1
                if not actual:
                    gaps.writerow([name,l,c,w,role,dest,line])
                target = decls.get((dest,line,col))
                if not target or target[0]!=w or not target[2]:
                    reference['no_declaration']+=1
                    continue
                if (l,c) in declarations:
                    reference['declaration_sites']+=1
                    continue
                state = 'same' if actual==target[2] else 'missing' if not actual else 'different'
                reference[state]+=1
                if state!='same':
                    refs.writerow([name,l,c,w,role,actual,target[2],dest,line])
    timing = [[sorted(series)[int(len(series)*fraction)] for fraction in (.50,.95)] for series in zip(*times)]
    summary = dict(counts=counts,kinds=kinds,issues=issues,reference=reference,reference_run=reference_run,
                   coverage=coverage,median_p95_ms=timing)
    (folder/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    print(summary)


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('name')
    cli.add_argument('--jobs',type=int,default=5)
    cli.add_argument('--report',action='store_true')
    cli.add_argument('--reference',default='round8')
    cli.add_argument('--resume',action='store_true')
    args=cli.parse_args()
    folder=OUT/args.name
    folder.mkdir(parents=True,exist_ok=True)
    if not args.report:
        files=sorted(voc.sources(),key=lambda p:-p.stat().st_size)
        if args.resume:
            files=[f for f in files if not (folder/(voc.relative(f)+'.json.gz')).exists()]
        with ProcessPoolExecutor(args.jobs,initializer=voc.init) as pool,(folder/'log.txt').open('a',encoding='utf-8') as log:
            futures={pool.submit(scan,f,folder,args.name=='baseline'):f for f in files}
            for i,job in enumerate(as_completed(futures),1):
                try:
                    print(i,*job.result(),file=log,flush=True)
                except Exception:
                    print('FAILED',futures[job],file=log)
                    traceback.print_exc(file=log)
                    log.flush()
    report(folder,args.reference)
