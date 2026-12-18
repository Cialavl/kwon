"""Source-only navigation. Do not discover compilers, build trees, SDKs or saved links."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os,json,re
from cpp_source_context import SourceIndex
from cpp_include_paths import revision
from cpp_saved_links import location
from cpp_header_index import build,INCLUDE
from cpp_source_recovery import Recovery

def at_column(row,col):
    if row.isascii():return col
    return len(row.encode('utf-16-le')[:2*col].decode('utf-16-le','ignore'))

def column(row,offset):
    return offset if row.isascii() else len(row[:offset].encode('utf-16-le'))//2

def names_at(row,col):
    pos=at_column(row,col)
    left=min(len(row),pos)
    if left and (left==len(row) or not ('x'+row[left]).isidentifier()):left-=1
    while left and ('x'+row[left-1]).isidentifier():left-=1
    m=re.compile(r'[^\W\d]\w*').match(row,left)
    if m and left<=pos<=m.end():return column(row,left),m[0]
    return col,''

class Workspace:
    def __init__(self,root):
        self.root=Path(root).absolute()
        self.scratch=TemporaryDirectory(prefix='kwon-source-')
        self.overlay=Path(self.scratch.name)/'files.json'
        self.buffers={}
        self.current=None
        self.reindex()

    def reindex(self):
        self.current=None
        index=self.index=SourceIndex(self.root,isolated=True)
        self.allowed=set(index.units).union(p for files in index.names.values() for p in files)
        # Deny fallthrough, including absolute #include and parent-relative escapes.
        # Only original source paths are exported, no external search roots.
        roots=[{'type':'file','name':str(p),'external-contents':str(p)} for p in sorted(self.allowed)]
        self.overlay.write_text(json.dumps({'version':0,'case-sensitive':os.name!='nt',
            'fallthrough':False,'roots':roots},ensure_ascii=False),encoding='utf8')

    def close(self):
        self.scratch.cleanup()

    def include(self,path,name,quotes,env):
        rel=Path(name)
        if rel.anchor or not rel.name:return []
        for folder in ((path.parent,) if quotes else ())+env.includes:
            p=Path(os.path.abspath(folder/rel))
            if p in self.allowed:return [p]
        return [p for p in self.index.choices(rel) if p in self.allowed]

    def open(self,path,text,overlays=None):
        path=Path(path)
        if path not in self.allowed:raise ValueError('Not a project file: '+str(path))
        env=self.index.profile(path,text=text)
        overlays=overlays or {}
        selected={p:s for p,s in overlays.items() if p!=path and p in self.allowed}
        data=build(path,text,env,selected,None,None,sandbox=self)
        if not data:raise ValueError('Source translation unit unavailable: '+str(path))
        self.current=Document(self,path,text,env,data,selected)
        return self.current

class Document:
    def __init__(self,workspace,path,text,env,data,overlays):
        self.text=text
        self.overlays=overlays
        self.excluded=data['excluded']
        self.disabled=self.excluded.get(path,set())
        self.recovery=None
        self.workspace=workspace
        self.path=path
        self.rows=text.split('\n')
        self.links={(l,c,w):(Path(p),dl,dc) for l,c,w,p,dl,dc,*_ in data['links']}
        self.types=data['types']
        self.declarations=data['declarations']
        self.includes={}
        self.inputs=data['inputs']
        self.errors=data['errors']
        for i,row in enumerate(self.rows):
            if '#' not in row and 'import' not in row:continue
            m=INCLUDE.match(row)
            if not m:continue
            n=1 if m[1] else 2
            target=data['includes'].get(i)
            files=[target] if target else workspace.include(path,m[n],n==1,env)
            self.includes[i]=(column(row,m.start(n))-1,column(row,m.end(n))+1,files)

    def request(self,op,line,col):
        if not 0<=line<len(self.rows):return
        if op=='definition' and line in self.includes:
            a,b,files=self.includes[line]
            if a<=col<=b:return [location(p,0,0,'') for p in files]
        col,word=names_at(self.rows[line],col)
        if not word:return
        key=(line,col,word)
        target=self.links.get(key)
        value=self.types.get(key)
        if not target and key not in self.declarations:
            if self.recovery is None:self.recovery=Recovery(self,self.text,self.overlays)
            found=self.recovery.resolve(key)
            if found:
                target,value,evidence=found
                if op=='definition':
                    hit=dict(location(*target,word),kwonEvidence=evidence)
                    if line in self.disabled:hit['kwonCondition']='未启用分支'
                    return [hit]
        if op=='definition':
            if target:return [location(*target,word)]
            return []
        if not value or value in ('<dependent type>','<overloaded function type>'):return
        if op=='type':return value
        if op=='hover':
            return dict(text=word+'\n// '+value,range=location(self.path,line,col,word)['range'])

class Session:
    """One independent process per workspace, shared by editor navigation requests."""
    def __init__(self):
        self.workspace=None

    def request(self,req):
        path=Path(req['path']).absolute()
        root=Path(req.get('workspace',{}).get('root') or path.parent).absolute()
        if not path.is_relative_to(root):return
        if not self.workspace or self.workspace.root!=root:
            if self.workspace:self.workspace.close()
            self.workspace=Workspace(root)
        ws=self.workspace
        if req.get('invalidate') or ws.index.changed():ws.reindex()
        for p in req.get('closed',()):
            ws.buffers.pop(Path(p),None)
            ws.current=None
        for doc in req.get('files',()):
            file=Path(doc['path'])
            if file in ws.allowed:ws.buffers[file]=(doc['version'],doc['text'])
            ws.current=None
        if path not in ws.allowed or path not in ws.buffers or ws.buffers[path][0]!=req['version']:return
        if not ws.current or ws.current.path!=path or any(revision(p)!=stamp for p,stamp in ws.current.inputs):
            ws.open(path,ws.buffers[path][1],{p:t for p,(_,t) in ws.buffers.items()})
        return ws.current.request(req['op'],req['line'],req['character'])

def main():
    import sys,traceback
    session=Session()
    try:
        for raw in sys.stdin.buffer:
            req={}
            try:
                req=json.loads(raw)
                result=dict(value=session.request(req))
            except Exception as exc:
                traceback.print_exc(file=sys.stderr)
                result=dict(error=str(exc))
            result['id']=req.get('id')
            print(json.dumps(result,ensure_ascii=False),flush=True)
    finally:
        if session.workspace:session.workspace.close()

if __name__=='__main__':main()
