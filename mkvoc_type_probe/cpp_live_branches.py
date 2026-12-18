"""Preserve the actual including translation unit across F12 and subsequent header queries."""
from pathlib import Path
import re
from cpp_symbols import at_utf16
from cpp_navigation import path_key
from cpp_build_context import discover,revision
from cpp_dependencies import CPP,MODULES
from cpp_saved_links import location
import cpp_header_index as headers
import cpp_build_inventory as inventory

def compiled(unit):
    env=getattr(unit,'compile_profile',None)
    if env and env.build and not unit.imports and not unit.module:
        return Path(unit.path),env

def included(unit,file):
    return getattr(unit,'header_verified',False) and file in getattr(unit,'header_active',())

class Branches:
    def __init__(self):
        self.parents={}
        self.recorded={}
        self.selection=None

    def parent(self,project,path):
        # Never substitute an unrelated source merely because it is near the header.
        scope=(project.local_modules.workspace,project.local_modules.selection)
        if scope!=self.selection:
            self.selection=scope
            self.parents.clear()
            self.recorded.clear()
        self.recorded.pop(path,None)
        ticket=self.parents.get(path)
        if ticket:
            source=ticket[0]
            key=path_key(source)
            if key in project.versions:
                return compiled(project.index.units[key])
            # A preview tab might have been reused for this very header.
            # Revalidate the closed owner's profile if its build inputs change.
            if len(ticket)==3 and all(revision(p)==v for p,v in ticket[2].items()):
                return source,ticket[1]
            watch={}
            try:
                target=discover(source,watch,project.local_modules.selection)
                env=target and target.profiles.get(source)
                if env and env.build:
                    self.parents[path]=(source,env,watch)
                    return source,env
            except (ValueError,KeyError,TypeError,OSError):
                pass
            self.parents.pop(path,None)
        found=[]
        for key in project.versions:
            unit=project.index.units[key]
            owner=compiled(unit)
            if not owner:continue
            if path in unit.tree.headers or path in getattr(unit,'header_active',()):
                headers.table(project,unit,True)
                if included(unit,path):found.append(owner)
        if len(found)==1:return found[0]
        if not found:
            route=inventory.lookup(project.local_modules,path)
            if route:self.recorded[path]=route
            if isinstance(route,inventory.Choice):
                return route.source,route.env

    def prepare(self,project,u,req):
        op=req['op']
        if op not in ('definition','hover','type','tokens','buildActivity','implementation','editorAst'):return
        if project.immutable and getattr(u,'branch_prepared',False):return
        if getattr(u,'header_variants',()) and not u.module and not u.imports:
            variants(project,u)
            if u.variant_views:u.branch_prepared=True
            return
        path=Path(u.path)
        parent=None
        if path.suffix.lower() not in CPP|MODULES and not compiled(u):
            parent=self.parent(project,path)
        elif not compiled(u) and not u.module and not u.imports:
            self.recorded[path]=inventory.lookup(project.local_modules,path)
        route=self.recorded.get(path)
        if parent!=getattr(u,'header_parent',None) or route!=getattr(u,'build_route',None):
            u.tree=u.binding_tree
            u.__dict__.pop('syntax_checked',None)
            u.build_route=route
            u.header_parent=parent
            u.header_verified=False
            u.header_inactive=set()
            u.header_includes={}
            u.__dict__.pop('header_links',None)
            u.__dict__.pop('header_token',None)
        if route=='unobserved' and not parent and not compiled(u) and u.binding_tree.diagnostics:
            if getattr(u,'syntax_checked',None) is not u.binding_tree:
                from cpp_source_tree import source_view
                from cpp_context_tree import activate
                activate(u,source_view(u.binding_tree))
                u.syntax_checked=u.binding_tree
        if (parent or compiled(u)) and (headers.eligible(u) or op in ('buildActivity','editorAst')):
            headers.table(project,u,op!='tokens',constructors=op in ('buildActivity','editorAst'))
        u.branch_prepared=op!='tokens'

    def follow(self,project,u,hits):
        if not hits or not getattr(u,'header_verified',False):return hits
        entry=getattr(u,'header_parent',None) or compiled(u)
        if not entry:return hits
        here=Path(u.path)
        chosen=[]
        for hit in hits:
            file=Path(hit['path'])
            if file==here and hit['range']['start']['line'] in u.header_inactive:
                continue
            if (not project.immutable and file!=here and file!=entry[0] and
                    file.suffix.lower() not in CPP|MODULES and included(u,file)):
                scope=(project.local_modules.workspace,project.local_modules.selection)
                if scope!=self.selection:
                    self.selection=scope
                    self.parents.clear()
                    self.recorded.clear()
                self.parents[file]=entry
                if len(self.parents)>512:self.parents.pop(next(iter(self.parents)))
            if u.header_visits>1:
                if hit.pop('_kwonResolved',False):
                    if len(hits)>1:hit=dict(hit,kwonCondition='多次包含，各次展开指向不同位置')
                else:hit=dict(hit,kwonCondition='多次包含，候选来自一次展开')
            chosen.append(hit)
        return chosen

def variants(project,u):
    """Resolve each configured target independently and retain target-dependent bindings."""
    choices=u.header_variants
    overlays=headers.overlays_for(project,u)
    key=(choices,tuple((p,headers.cache.digest(s)) for p,s in overlays.items()))
    if key==getattr(u,'variant_key',None) and headers.valid(u.variant_inputs):return
    u.variant_views=[]
    u.variant_key=None
    u.header_inactive=set()
    inputs={}
    views=[]
    symbols=[]
    syntax=[]
    u.tree=u.binding_tree
    for name,env in choices:
        data=headers.build(Path(u.path),u.tree.text,env,overlays,None,None,want_tree=True)
        if 'inactive' not in data:return
        syntax.append((name,data.get('syntax')))
        inputs.update(data['inputs'])
        links={(l,c,w):(p,dl,dc) for l,c,w,p,dl,dc,*_ in data['links']}
        symbols.append({(l,c,w):(Path(p),dl,dc,kind,label) for l,c,w,p,dl,dc,kind,label in data['links']})
        views.append((name,headers.activity.disabled_lines(data['inactive']),dict(data['physical']),links))
    if not views or not headers.valid(inputs.items()):return
    u.header_inactive=set.intersection(*(view[1] for view in views))
    u.variant_excluded=u.header_inactive
    u.variant_inputs=tuple(inputs.items())
    # Only supply a common binding to consumers that accept a single symbol.
    # A disabled target has no spelling to compare, a missing active hit does.
    common={}
    for key0 in set().union(*(v.keys() for v in symbols)):
        hits={v.get(key0) for v,view in zip(symbols,views) if key0[0] not in view[1]}
        if len(hits)==1 and None not in hits:common[key0]=hits.pop()
    u.variant_links=common
    pending=u.__dict__.pop('header_task',None)
    if pending:pending.cancel()
    u.__dict__.pop('header_constructors',None)
    u.__dict__.pop('header_links',None)
    u.variant_views=views
    u.variant_key=key
    # The shared binding view cannot represent two active sets of flags.
    from cpp_context_tree import activate,combine
    activate(u,combine(syntax,len(u.tree.text)),multiple=True)

def by_target(u,req):
    line=req.get('line',0)
    views=u.variant_views
    enabled=[name for name,inactive,_,_ in views if line not in inactive]
    if req['op']=='buildActivity':
        return dict(source=str(u.path),targets=enabled,inactive=sorted(u.variant_excluded),
                    status='inactive' if not enabled else 'active' if len(enabled)==len(views) else 'varies')
    if req['op']!='definition':return
    if not enabled:return []
    col=req['character']
    off=at_utf16(u.tree,line,col)
    row=u.tree.text.split('\n')[line]
    pos=off-u.tree.starts[line]
    match=headers.INCLUDE.match(row)
    if match:
        n=1 if match[1] else 2
        if not match.start(n)-1<=pos<=match.end(n):return
        word=''
    else:
        left=pos
        while left and (row[left-1].isalnum() or row[left-1]=='_'):left-=1
        right=pos
        while right<len(row) and (row[right].isalnum() or row[right]=='_'):right+=1
        word=row[left:right]
        if not word:return
        col=len(row[:left].encode('utf-16-le'))//2
    hits={}
    for name,inactive,includes,links in views:
        if line in inactive:continue
        target=links.get((line,col,word)) if word else (includes[line],0,0) if line in includes else None
        if target:hits.setdefault(target,[]).append(name)
    if not hits:return
    result=[]
    for target,names in hits.items():
        hit=location(*target,word)
        # A target in which the token does not exist has no competing
        # binding. Keep attribution without warning when all active views agree.
        hit['kwonTargets']=names
        if len(names)!=len(enabled):hit['kwonCondition']=' | '.join(names)
        result.append(hit)
    return result

def answer(u,req):
    if getattr(u,'header_variants',()) and getattr(u,'variant_views',None):
        result=by_target(u,req)
        if req['op']!='buildActivity':return result
    else:result=None
    verified=getattr(u,'header_verified',False) and not getattr(u,'header_failed',False)
    line=req.get('line',0)
    if req['op']=='buildActivity':
        owner=getattr(u,'header_parent',None) or compiled(u)
        route=getattr(u,'build_route',None)
        if not owner and route=='unobserved':
            return dict(status='unobserved',source=None,inactive=[])
        result=result or {'source':str(owner[0]) if owner else None,
                'status':('inactive' if line in u.header_inactive else 'active') if verified else 'unknown',
                'inactive':sorted(u.header_inactive) if verified else []}
        if verified and isinstance(route,inventory.Choice):
            result.update(includingUnits=route.count,representative=route.count>1,target=route.target)
        if verified and u.header_visits>1:
            result['visits']=u.header_visits
            if line in u.header_varying:result['status']='varies'
        if result['status']!='unknown' and re.match(r'^\s*#\s*(?:if|ifdef|ifndef|elif|elifdef|elifndef|else|endif)\b',
                                                   u.tree.text.split('\n')[line]):
            result['status']='control'
        return result
    if not verified:return
    if line in u.header_inactive and req['op'] in ('definition','implementation'):
        return []
    if req['op']=='definition' and u.header_visits>1:
        from cpp_expansion_links import lookup
        known=lookup(u,req)
        if known:
            word,targets=known
            return [dict(location(*target,word),_kwonResolved=True) for target in targets]
    if req['op']=='definition' and line in u.header_includes:
        # The concrete included file accounts for macro names, /FI and include order.
        row=u.tree.text.split('\n')[line]
        match=headers.INCLUDE.match(row)
        if match:
            n=1 if match[1] else 2
            pos=at_utf16(u.tree,line,req['character'])-u.tree.starts[line]
            if match.start(n)-1<=pos<=match.end(n):
                return [location(u.header_includes[line],0,0,'')]
