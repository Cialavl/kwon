"""Check ambiguous F12 sets using separate in-memory files for repeated inclusions."""
from opencv_built import *
from opencv_built_llvm import options,runtime,path_of,lines,point,skipped
import csv

def isolate(index,flags,owner,header,visits,hashes):
    """Give each include on a real route its own virtual spelling, keeping line numbers."""
    original=index.parse(str(owner),args=flags,options=513)
    if any(d.severity>=3 for d in original.diagnostics):return
    routes=[]
    stack=[]
    for inc in original.get_includes():
        if not inc.include:continue
        dst=path_of(inc.include.name)
        src=path_of(inc.source.name) if inc.source else None
        stack[inc.depth-1:]=[(src,inc.location.line,dst)]
        if dst==header:
            routes.append(tuple(stack))
    if len(routes)!=visits or len(set(routes))!=visits:return
    names={():owner}
    real={owner:owner}
    buffers={}
    files=[]
    for route in routes:
        for depth,(parent,line,target) in enumerate(route):
            if not parent or not (target in hashes or target.is_relative_to(BUILD)):return
            key=route[:depth+1]
            if key in names:continue
            previous=names[route[:depth]]
            if real[previous]!=parent:return
            if previous not in buffers:
                if parent in hashes:text=read(parent,hashes[parent])
                else:text=parent.read_text(encoding='utf-8-sig')
                if parent!=owner and re.search(r'\b(?:__FILE__|__FILE_NAME__|__TIMESTAMP__)\b|#\s*pragma\s+once',text):return
                buffers[previous]=text.split('\n')
            lines=buffers[previous]
            if not re.match(r'^\s*#\s*include\s+',lines[line-1]) or lines[line-1].rstrip().endswith('\\'):return
            copy=target.with_name('kwon_check_'+str(len(names))+'_'+target.name)
            if copy.exists():raise ValueError(copy)
            names[key]=copy
            real[copy]=target
            # Unwritten CXUnsavedFile names must match the spelling in the
            # include directive, including Windows separators.
            lines[line-1]='#include "'+str(copy)+'"'
        files.append(names[route])
    text=read(header,hashes[header])
    if re.search(r'\b(?:__FILE__|__FILE_NAME__|__TIMESTAMP__)\b|#\s*pragma\s+once',text):return
    return files,real,[(str(p),'\n'.join(s)) for p,s in buffers.items()]+[(str(p),text) for p in files]

def separate(header,owner,visits,sites,hashes):
    flags,kind=options(owner)
    if kind!='direct':return {}
    _,ci,index=runtime()
    setup=isolate(index,flags,owner,header,visits,hashes)
    if not setup:return {}
    files,real,buffers=setup
    tu=index.parse(str(owner),args=flags,unsaved_files=buffers,options=513)
    errors=[d.spelling for d in tu.diagnostics if d.severity>=3]
    if errors:
        print('Cannot check',header,errors[0],flush=True)
        return {}
    seen=Counter(path_of(e.include.name) for e in tu.get_includes() if e.include)
    if any(seen[f]!=1 for f in files) or seen[header]:return {}
    contexts=[]
    for f in files:
        fid=tu.get_file(str(f))
        contexts.append((fid,skipped(tu,ci,fid)))
    result={}
    for line,col,word in sites:
        prefix=lines(header)[line-1].encode('utf-16-le')[:2*(col-1)].decode('utf-16-le')
        choices=set()
        for fid,mask in contexts:
            if line in mask:continue
            loc=ci.SourceLocation.from_position(tu,fid,line,len(prefix.encode())+1)
            cur=ci.Cursor.from_location(tu,loc)
            ref=cur.referenced
            if not ref or not ref.location.file or ref.spelling!=word:break
            target=path_of(ref.location.file.name)
            target=real.get(target,target)
            if target not in hashes:break
            row=ref.location.line
            body=lines(target)[row-1]
            x=point(body,ref.location.column)
            if not body.encode('utf-16-le')[x*2:].decode('utf-16-le').startswith(word):break
            choices.add((relative(target),row,x+1))
        else:
            if len(choices)>1:result[line,col,word]=choices
    return result

def main(label,oracle):
    db=connect()
    hashes={SRC/p:d for p,d in db.execute('select path,sha from files')}
    if db.execute('select build from identity').fetchone()!=(seal(),):raise ValueError('Changed source')
    total=Counter()
    with (HOME/(label+'-sets.csv')).open('w',encoding='utf-8-sig',newline='') as f:
        out=csv.writer(f)
        out.writerow(('path','line','col','word','owner','visits','first','expected_set','actual','review'))
        for fid,path,meta in db.execute("select f.id,f.path,r.meta from files f join runs r on r.file=f.id where label=? and json_extract(r.meta,'$.visits')>1",(label,)):
            m=json.loads(meta)
            if not m['owner']:continue
            items={}
            for line,col,word,first,hits in db.execute("""select s.line,s.col,s.word,v.targets,k.targets from sites s
              cross join results k on k.label=? and k.site=s.id cross join results v on v.label=? and v.site=s.id
              where s.file=? and k.state='multi' and v.state='ref'""",(label,oracle,fid)):
                if SRC/json.loads(first)[0][0] in hashes:items[line,col,word]=(first,hits)
            if not items:continue
            sets=separate(SRC/path,SRC/m['owner'],m['visits'],items,hashes)
            for key,(first,hits) in items.items():
                choices=sets.get(key,set())
                if not choices or tuple(json.loads(first)[0]) not in choices:status='not_confirmed'
                elif {tuple(x) for x in json.loads(hits)}==choices:status='complete_set'
                else:status='different_set'
                total[status]+=1
                out.writerow((path,*key,m['owner'],m['visits'],first,pack(sorted(choices)),hits,status))
    print(total)

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--label',default='kwon092final')
    cli.add_argument('--oracle',default='llvm092')
    args=cli.parse_args()
    main(args.label,args.oracle)
