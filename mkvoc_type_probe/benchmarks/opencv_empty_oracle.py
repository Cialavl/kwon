"""Separate LLVM reference restricted to the project, with no installed headers."""
from functools import lru_cache
from opencv_empty import BASE,Path
from opencv_oracle import annotated,point,skipped,path_of
from cpp_clang_api import runtime

@lru_cache(maxsize=1)
def directories():
    return (BASE/'include',*sorted(p for p in BASE.glob('modules/*/include') if p.is_dir()))

@lru_cache(maxsize=160)
def lines(p):
    try:return p.read_text(encoding='utf-8-sig',errors='replace').split('\n')
    except OSError:return []

def run(path,text,sites):
    _,ci,index=runtime()
    flags=['-x','c++','-std=c++17','--target=x86_64-pc-windows-msvc','-fms-extensions',
           '-fms-compatibility-version=19.52','-w','-ferror-limit=0','-nostdinc','-nostdinc++','-nobuiltininc']
    # Literal directory-wide definition at the beginning of modules/CMakeLists.txt.
    if path.is_relative_to(BASE/'modules') and 'add_definitions(-D__OPENCV_BUILD=1)' in (BASE/'modules/CMakeLists.txt').read_text('utf8'):
        flags+=['-D__OPENCV_BUILD=1']
    flags.extend('-I'+str(p) for p in directories())
    tu=index.parse(str(path),args=flags,unsaved_files=[(str(path),text)],options=513)
    errors=[d for d in tu.diagnostics if d.severity>=3]
    details={'errors':len(errors),'examples':[d.spelling[:150] for d in errors[:3]]}
    disabled=skipped(tu,ci,tu.get_file(str(path)))
    bad={d.location.line for d in errors if d.location.file and path_of(d.location.file.name)==path}
    table={(l,c):(sid,w) for sid,off,l,c,w,role in sites}
    rows={}
    here=text.split('\n')
    for event in tu.get_includes():
        if not event.include:continue
        p=path_of(event.include.name)
        if not p.is_relative_to(BASE):raise ValueError('Outside project: '+str(p))
        if event.source and path_of(event.source.name)==path:
            rows[('include',event.location.line)]=('ref',[[p.relative_to(BASE).as_posix(),1,1]],['include',''])
    def anchor(ref,word):
        location=ref.location
        if not location.file:return
        dest=path_of(location.file.name)
        if not dest.is_relative_to(BASE):return
        body=here if dest==path else lines(dest)
        l=location.line
        if not 1<=l<=len(body):return
        row=body[l-1]
        col=point(row,location.column)
        tail=row.encode('utf-16-le')[col*2:].decode('utf-16-le')
        if not tail.startswith(word) or (len(tail)>len(word) and ('a'+tail[len(word)]).isidentifier()):return
        return [dest.relative_to(BASE).as_posix(),l,col+1]
    for token,cur in annotated(tu,ci):
        loc=token.location
        if loc.line not in range(1,len(here)+1):continue
        col=point(here[loc.line-1],loc.column)+1
        item=table.get((loc.line,col))
        if not item:continue
        sid,word=item
        if token.spelling!=word:continue
        if cur._kind_id==501:
            rows[sid]=('declaration',[],None)
            continue
        ref=cur.referenced
        if not ref or ref._kind_id==49:continue
        target=anchor(ref,word)
        if not target:continue
        if target==[path.relative_to(BASE).as_posix(),loc.line,col]:
            if cur._kind_id in range(1,41):rows[sid]=('declaration',[],None)
            continue
        if cur._kind_id in range(1,41):
            # Recovery cursors can point a token in a dependent type to
            # the enclosing declaration. Keep this uncertainty visible.
            rows[sid]=('recovery',[target],[ref._kind_id,cur._kind_id])
            continue
        choices=[target]
        if ref._kind_id in (2,3,4,5,8,21,24,25,26,30,31,32):
            definition=ref.get_definition()
            if definition and ref.get_usr() and definition.get_usr()==ref.get_usr():
                alternate=anchor(definition,word)
                if alternate and alternate!=target:choices.append(alternate)
        rows[sid]=('ref',choices,[ref._kind_id,cur._kind_id])
    result=[]
    for sid,off,l,c,word,role in sites:
        row=rows.get(('include',l) if role=='include' else sid)
        if l in disabled:row=('inactive',[],None)
        if not row:row=('unresolved',[],None)
        state,targets,info=row
        if state=='ref':
            if l in bad:state='error_line'
            elif errors:state='partial'
        result.append((sid,state,targets,info))
    return result,details
