"""Materialize the active editor syntax tree without disturbing the binding index."""
from bisect import bisect_right
from collections import defaultdict
from functools import lru_cache
from cpp_build_activity import physical

def statement_fragment(parser,original,profile,**context):
    """A statement include is only accepted if the whole block parses."""
    from cpp23_syntax import adapted
    from cpp_ast import Tree,ParseError
    prefix='void __kwon_fragment() {\n'
    text=original.text
    try:
        wrapped=prefix+text+'\n}'
        if context.get('inherited'):
            from cpp23_projection import project
            view=project(parser,wrapped,original.path,profile,inherited=context['inherited'])
            block=view.restore(adapted(parser,original.path,view.expanded,profile))
        else:block=adapted(parser,original.path,wrapped,profile,**context)
    except (ValueError,ParseError):return
    if block.diagnostics or len(block.root.children)!=1:return
    outer=next(block.root.walk('CompoundStatement'),None)
    if not outer or not outer.children:return
    raw=block.snapshot()
    raw['nodes']=[[-1,'TranslationUnit','',0,len(text)],[0,'CompoundStatement','fragment',0,len(text)]]
    indices={outer:1}
    for node in outer.walk():
        if node==outer:continue
        a,b=node.start-len(prefix),node.end-len(prefix)
        if not 0<=a<=b<=len(text):return
        indices[node]=len(raw['nodes'])
        raw['nodes'].append([indices[node.parent],node.kind,node.role,a,b,node.attrs])
    result=Tree(original.path,text,raw)
    result.adaptations=dict(result.adaptations,statement_fragment=1)
    for key in ('include_watch','reflection','annotation_starts'):
        if hasattr(original,key):setattr(result,key,getattr(original,key))
    return result

class Offsets:
    """Convert physical UTF-8 byte offsets to Python source spans."""
    def __init__(self,text):
        self.size=len(text.encode())
        self.stops=[]
        self.delta=[0]
        if not text.isascii():
            offset=0
            for i,c in enumerate(text):
                if c.isascii():continue
                offset+=len(c.encode())-1
                self.stops.append(i+offset+1)
                self.delta.append(offset)
    def __call__(self,value):
        if value>self.size or value<0:raise ValueError('AST span outside file')
        return value-self.delta[bisect_right(self.stops,value)]

def extract(tu,path,main,text,events):
    """Take declarations, expressions, statements and preprocessor records from this TU."""
    parents=defaultdict(set)
    stack=[]
    if path!=main:
        for inc in events:
            if not inc.source or not inc.include:continue
            stack[inc.depth-1:]=[(physical(inc.source.name),inc.location.line)]
            if physical(inc.include.name)==path:
                for owner,line in stack:parents[owner].add(line)
    offsets=Offsets(text)
    rows=[[-1,'TranslationUnit','',0,len(text),{'entry':str(main)}]]
    todo=[(0,tu.cursor.get_children())]
    ids={}
    while todo:
        parent,children=todo[-1]
        cur=next(children,None)
        if cur is None:
            todo.pop()
            continue
        kind=cur._kind_id
        loc=cur.location
        file=loc.file
        if not file:continue
        origin=physical(file.name)
        if origin!=path:
            if origin not in parents or kind>=500:continue
            span=cur.extent
            if not any(span.start.line<=line<=span.end.line for line in parents[origin]):continue
            todo.append((parent,cur.get_children()))
            continue
        span=cur.extent
        a,b=span.start,span.end
        if a.file and b.file and physical(a.file.name)==physical(b.file.name)==path and 0<=a.offset<=b.offset<=offsets.size:
            begin,end=offsets(a.offset),offsets(b.offset)
        else:
            begin=end=offsets(loc.offset)
        attrs={}
        name=cur.spelling
        if name:attrs['identifierLoc']=name
        if kind<40 or 100<=kind<200:
            spelling=cur.type.spelling
            if spelling:attrs['type']=spelling
        if not loc.int_data & 0x80000000:
            base=loc.int_data-loc.offset
            attrs['instance']=ids.setdefault(base,len(ids)+1)
        try:label=cur.kind.name
        except ValueError:label='Cursor'+str(kind)
        role=('preprocessor' if kind>=500 else 'declaration' if kind<=39 else
              'reference' if kind<=50 else 'expression' if kind<200 else 'statement' if kind<300 else 'attribute')
        rows.append([parent,label,role,begin,end,attrs])
        if kind<500:todo.append((len(rows)-1,cur.get_children()))
    if len(rows)==1:return None
    return dict(frontend='libclang',entry=str(main),nodes=rows,diagnostics=[])

def activate(unit,view,*,multiple=False):
    from cpp_ast import Tree
    original=unit.binding_tree
    if not view or (not multiple and len(view['diagnostics'])>=len(original.diagnostics)) or (multiple and view['diagnostics']):
        unit.tree=original
        return
    raw=dict(offsets=True,version=view['frontend'],wrapped=False,diagnostics=view['diagnostics'],
             headers={},adaptations={},fixes=(0,0),nodes=view['nodes'])
    tree=Tree(original.path,original.text,raw)
    for key in ('headers','external_headers','include_watch','annotation_starts','reflection'):
        if hasattr(original,key):setattr(tree,key,getattr(original,key))
    tree.adaptations=dict(view.get('adaptations',{}),originalDiagnostics=len(original.diagnostics))
    tree.editor_frontend=view['frontend']
    tree.context_notes=view.get('notes',[])
    unit.tree=tree

def combine(variants,size):
    if not variants or any(not view for _,view in variants):return
    rows=[[-1,'TranslationUnit','',0,size]]
    for name,view in variants:
        base=len(rows)
        rows.append([0,'BuildTarget','configuration',0,size,{'target':name}])
        rows.extend([[parent+base,*fields] for parent,*fields in view['nodes'][1:]])
    return dict(frontend='libclang',nodes=rows,diagnostics=[])
