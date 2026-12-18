"""Optional source grammar for files outside the active build. Does not infer ABI or missing SDKs."""
from pathlib import Path
from functools import lru_cache
import sys,re
from cpp23_syntax import LEX
from cpp_context_tree import Offsets

@lru_cache(maxsize=2)
def grammar(objc):
    folder=Path(__file__).resolve().parents[1]/'build'/'mkvoc_type_probe'/'ast'/'grammars'
    if not folder.is_dir():return
    sys.path.insert(0,str(folder))
    try:
        from tree_sitter import Language
        if objc:import tree_sitter_objc as lang
        else:import tree_sitter_cpp as lang
        return Language(lang.language())
    finally:sys.path.remove(str(folder))

def errors(node):
    todo=[node]
    while todo:
        cur=todo.pop()
        if cur.is_error or cur.is_missing:yield cur
        else:todo.extend(child for child in reversed(cur.children) if child.has_error)

def projection(text,objc,headers=(),*,fast=False):
    # Project dialect tokens onto syntax of equal byte width. All edits
    # have explicit nodes pointing to the original text, including attributes.
    buf=list(text)
    spans=[]
    covered=set()
    protected=bytearray(len(text))
    for t in LEX.finditer(text):
        if t[0].startswith(('//','/*')) or t['quote'] or t['delim'] is not None:
            protected[t.start():t.end()]=b'\1'*len(t[0])
    def edit(a,b,kind,replacement=''):
        if protected[a] or any(i in covered for i in range(a,b)):return
        if len(replacement)>b-a or not text[a:b].isascii() or '\n' in text[a:b]:return
        buf[a:b]=replacement.ljust(b-a)
        covered.update(range(a,b))
        spans.append((a,b,kind))
    def hide(a,b,kind):
        if protected[a] or any(i in covered for i in range(a,b)):return
        buf[a:b]=[' ' * (1 if fast else len(c.encode())) if c not in '\n\r' else c for c in text[a:b]]
        covered.update(range(a,b))
        spans.append((a,b,kind))
    def sub(pattern,kind,replacement=''):
        for m in re.finditer(pattern,text,re.M):
            edit(*m.span(),kind,replacement(m) if callable(replacement) else replacement)
    definitions=set(re.findall(r'(?m)^[ \t]*#[ \t]*define\s+(\w+)\(',text))
    # A statement macro can already contain its own terminating block.
    # Only trust function-like definitions in an actually included header.
    for p in headers:
        try:
            if p.stat().st_size>2_000_000:continue
            src=p.read_text(encoding='utf-8-sig',errors='replace')
            definitions.update(re.findall(r'(?m)^[ \t]*#[ \t]*define[ \t]+(\w+)\([^)\n]*\)[ \t]*\{',src))
        except OSError:continue
    # Parse continued preprocessing lines as one directive. A comment or
    # paste operator in a replacement list isn't a standalone C++ statement.
    for m in re.finditer(r'^[ \t]*#[ \t]*define[ \t]+\w+[^\n]*(?:\n|$)',text,re.M):
        if protected[m.start()]:continue
        if not m[0].rstrip().endswith('\\'):
            protected[m.start():m.end()]=b'\1'*len(m[0])
            continue
        b=m.end()
        while b<len(text):
            stop=text.find('\n',b)
            if stop==-1:stop=len(text)
            more=text[b:stop].rstrip().endswith('\\')
            b=stop+1
            if not more:break
        if fast:
            protected[m.start():min(b,len(text))]=b'\1'*(min(b,len(text))-m.start())
        else:hide(m.start(),min(b,len(text)),'MacroDefinition')
    if fast:
        sub(r'\b[A-Z]\w*_(?:FINAL_CLASS|FINAL)\b(?=\s*[:{])','ClassFinalSpecifier','final')
        sub(r'\b[A-Z]\w*_(?:ALWAYS_INLINE|FORCEINLINE)\b','InlineSpecifier','inline')
        sub(r'\b[A-Z]\w*_(?:INLINE_NS_BEGIN|INLINE_NS_END)\b','ScopeMacro')
    # Standalone macro declarations from local definitions or families of
    # consecutive declaration invocations. Retain their full token tree.
    calls=list(re.finditer(r'(?m)^[ \t]*([A-Za-z_]\w*)[ \t]*\(((?:[^\n;{}\\]*,[ \t]*\n)*[^\n;{}\\]*)\)[ \t]*(?:\\[ \t]*)?(?=//|$)',text))
    pairs=set()
    for left,right in zip(calls,calls[1:]):
        if left[1]==right[1] and re.fullmatch(r'[A-Z][A-Z0-9]+_[A-Za-z0-9_]+',left[1]) and text[left.end():right.start()].isspace():
            pairs.update((left.start(),right.start()))
    for m in calls:
        if m[1] not in definitions and m.start() not in pairs and not (
                re.fullmatch(r'[A-Z][A-Z_0-9]*_(?:IMPL|DECLARE|DEFINE|LOG)_\w+',m[1])
                and not re.search(r'[\n;{}]',m[2])):continue
        tokens=[x[0] for x in LEX.finditer(m[2])]
        if any(x in tokens for x in (';', '{', '}')):continue
        depth=0
        for x in tokens:
            depth+=(x=='(')-(x==')')
            if depth<0:break
        if not depth:hide(m.start(1),m.end(),'MacroInvocation')
    sub(r'\b(?:[A-Z][A-Z0-9_]*_(?:HOST_DEVICE|DEVICE|HOST|IN_OUT|INOUT|OUT|WRAP|PROP_RW|PROP|STDCALL|CDECL)(?=[ \t]+[\w*&])|WrlSealed|__(?:deref_)?(?:inout|in|out)(?:_opt)?|_(?:COM_)?(?:In|Out|Inout|Outptr)(?:_opt)?_|_Nonnull|_Nullable|FAR(?=\s*\*))\b','VendorAttribute')
    sub(r'\b[A-Z][A-Z0-9_]*_(?:NOEXCEPT|OVERRIDE|FINAL|RETURNS_RETAINED|RETURNS_NOT_RETAINED)\b(?=\s*(?:[{:;=]|//))','VendorAttribute')
    sub(r'\b(?:_Acquires_lock_|_Releases_lock_|InspectableClass)\([^()\n]*\)','VendorAnnotation')
    sub(r'\b(?:IFACEMETHODIMP_|STDMETHODIMP_)\((\w+)\)','ReturnTypeMacro',lambda m:m[1])
    sub(r'\b__interface\b','InterfaceSpecifier','struct')
    sub(r'\b__declspec\s*\((?:[^()\n]|\([^()\n]*\))*\)','DeclarationAttribute')
    sub(r'\b__vector(?=\s+(?:float|double|unsigned|signed|int|char|short|long|bool)\b)','VectorType')
    sub(r'(?<=["])[ \t]*[A-Z][A-Z0-9_]*_FORMAT\b','StringMacro')
    sub(r'^[ \t]*@[A-Za-z_]\w*@(?=[ \t]*$)','ConfigurePlaceholder')
    sub(r'\btypename\s+(?=\w+(?:::\w+)+\s*\()','DependentTypeSpecifier')
    sub(r'<<<[^;{}\n]+?>>>(?=\s*\()','KernelExecutionConfig')
    sub(r'\b[A-Z]\w*_ALIGNED\(\s*\d+\s*\)','AlignmentSpecifier')
    sub(r'\b(?:__host__|__device__|__global__|__constant__|__shared__|__forceinline__|__noinline__|__restrict__?|__stdcall|__cdecl|__fastcall|__declspec\s*\(\w+\)|__align__\s*\(\w+\)|JNIEXPORT|JNICALL|WINAPI|STDMETHODCALLTYPE|CALLBACK|APIENTRY|CL_API_CALL|CL_CALLBACK)\b','VendorAttribute')
    sub(r'\b__align__\s*\(\s*\w+\s*\)','AlignmentSpecifier')
    sub(r'\b(?:[A-Z][A-Z_0-9]*_)?(?:API|FMT_CONST|EXPORTS?(?:_W(?:_SIMPLE)?)?|IMPORTS?|API_CALL|CALLCONV|NORETURN|NOEXCEPT|DEPRECATED|FORCE_INLINE)\b(?=[ \t]+\w|[ \t]*@)','DeclarationAttribute')
    sub(r'^[ \t]*(?:[A-Z]\w*_(?:NAMESPACE_(?:BEGIN|END)|SUPPRESS_DEPRECATED_(?:START|END)|PLUGIN_CALL_(?:BEGIN|END))|NS_ASSUME_NONNULL_(?:BEGIN|END)|PyObject_HEAD|PyObject_VAR_HEAD|Q_OBJECT|Q_SIGNALS|Q_SLOTS)\b','ScopeMacro')
    sub(r'\bslots\b(?=\s*:)','SlotSpecifier')
    sub(r'\bsignals\b(?=\s*:)','SignalSpecifier','public')
    winrt=bool(re.search(r'\b(?:ref\s+(?:new|class|struct)|Platform::|Windows::|sealed\b)|\w\^(?=\s+\w)',text))
    sub(r'\[(?:Windows::\w+::)+\w+(?:::\w+)*(?:\([^()\n]*\))?\]','RuntimeAttribute')
    if winrt:
        sub(r'\bpartial\s+(?=ref\s+class)','PartialSpecifier')
        sub(r'\bprotected(?=\s+private\s*:)','RuntimeAccess')
        sub(r'(?<=[\w>])\^(?=[ \t]*$)','HandleType','*')
        sub(r'\b(?:public\s+|private\s+)?(?:ref|value)\s+(?=class\b|struct\b|new\b)','RuntimeSpecifier')
        sub(r'\b(?:sealed|abstract|property|event(?=[ \t]+\w+))\b','RuntimeSpecifier')
        sub(r'\binternal(?=\s*:)','RuntimeAccess','public')
        sub(r'\^(?=[ \t]*[\w,>)&;{^=])','HandleType','*')
        sub(r'\b(?:public|private)\s+(?=(?:enum|delegate|interface)\b)','RuntimeVisibility')
        sub(r'\bdelegate(?=[ \t]+\w+)','RuntimeDelegate')
        sub(r'\bunsigned(?=\s+int\s*\()','SignSpecifier')
        sub(r'(?<=[\w>])%(?=[ \t]+\w)','TrackingReference','&')
    if objc:
        sub(r'(?<=- )\w+_UNUSED\(\w+\)','ObjCMethodMacro',lambda m:m[0].split('(')[1][:-1])
        sub(r'^[ \t]*#[ \t]*(?:if|elif|else|endif|ifdef|ifndef|pragma)\b[^\n]*','PreprocessingDirective')
        sub(r'\b(?:NS_REFINED_FOR_SWIFT|NS_DESIGNATED_INITIALIZER|NS_UNAVAILABLE|IB_DESIGNABLE|IBInspectable|IBOutlet)\b','ObjCAttribute')
        sub(r'\b(?:NS_SWIFT_NAME|NS_CLASS_AVAILABLE|NS_SWIFT_UNAVAILABLE|API_AVAILABLE)\((?:[^()\n]|\([^()\n]*\))*\)','ObjCAttribute')
        sub(r'\b(?:\w+::)+\w+(?:<(?:[^<>;\n]|<[^<>;\n]*>)*>)?', 'QualifiedType','T')
        sub(r'(?<=[\w>])&(?=\s*(?:\)|\w))','ReferenceQualifier','*')
    sub(r'\b(?:[A-Z]\w*_)UNUSED\((?:const\s+)?\w+\)(?=\s+\w+\s*=)','TypeMacro',lambda m:m[0].split('(')[1][:-1])
    sub(r'(?<=\()\w+::\*(?=\w+\)\s*\()','MemberFunctionPointer','*')
    sub(r'->\*(?=\w+)','PointerMemberOperator','->')
    sub(r'\b\w+\s*::\s*(?=\*>\s*\()','PointerMemberScope')
    sub(r'(?<!\w)void\s*\*(?=\s*=\s*0\s*[, )])','UnnamedPointerType','T')
    if '#import' in text:
        sub(r'(?<=for \()([^();]+)\s+in\s+(?=\w+\))','FastEnumeration',lambda m:m[1]+' :')
        sub(r'\[\w+\s+\w+(?::(?:[^\[\]\n]|\[[^\[\]\n]*\])*)?\](?=;)','ObjCMessage','msg()')
    for t in re.finditer(r'\b([A-Za-z_]\w*)\(\s*(?:unsigned\s+)?(?:char|short|int|long|float|double)(?=\s*,)',text):
        if t[1] in definitions:edit(t.start(),t.end(),'MacroTypeArgument',t[1]+'(T')
    sub(r'(?<=->)operator[ \t]*(?:\(\)|\[\]|[=+*/!-]|bool)(?=\s*\()','OperatorFunctionId','call')
    return ''.join(buf),spans

class Edits(list):
    def __init__(self,items):
        super().__init__(items)
        self.alternates=[]

def conditionals(engine,text,projected,changes):
    """A directive can split an expression, an else clause or a linkage block.
    Keep the directives, project spanning syntax, and parse both sides of
    any split alternatives. These are syntax views, never build decisions.
    """
    from cpp23_directives import Directives
    pp=Directives(text,'')
    groups=[]
    stack=[]
    hidden=[]
    for m in re.finditer(r'^[ \t]*#[ \t]*(if|ifdef|ifndef|elif|elifdef|elifndef|else|endif)\b(?:[^\n]*\\\n)*[^\n]*',projected,re.M):
        kind=m[1]
        try:pp.conditional(kind,m.start())
        except ValueError:return
        if kind in ('if','ifdef','ifndef'):stack.append([m])
        elif kind=='endif':
            group=stack.pop()+[m]
            if len(group)==2:hidden.extend(group)
            else:groups.append(group)
        else:stack[-1].append(m)
    if stack or not (hidden or groups):return
    original=Offsets(text)
    source=projected.encode()
    # Equal byte width is required. A masked comment can contain Unicode.
    if len(source)!=original.size:return
    starts=[0]
    for i,c in enumerate(projected):
        starts.append(starts[-1]+len(c.encode()))
    def variant(split,choices):
        buf=bytearray(source)
        edits=Edits(changes)
        def blank(a,b,kind):
            start,stop=starts[a],starts[b]
            buf[start:stop]=re.sub(rb'[^\r\n]',b' ',buf[start:stop])
            edits.append((original(start),original(stop),kind))
        for m in hidden:blank(*m.span(),'ConditionalDirective')
        for group,arm in zip(split,choices):
            for m in group:blank(*m.span(),'ConditionalDirective')
            for i,(a,b) in enumerate(zip(group,group[1:])):
                if i!=arm:blank(a.end(),b.start(),'AlternativeBranch')
        return engine.parse(bytes(buf)).root_node,edits
    base,edits=variant([],[])
    if not base.has_error:return base,edits
    rows=[x.start_point.row for x in errors(base)]
    split=[g for g in groups if any(projected.count('\n',0,g[0].start())-1<=row<=projected.count('\n',0,g[-1].end()) for row in rows)]
    split=[g for g in split if not any(g[0].start()<h[0].start()<g[-1].end() for h in split)]
    for sets in (split,groups):
        if not sets or len(sets)>256:continue
        # Each explicit arm needs a successful parse with every ancestor
        # selecting that arm. Share a pass between disjoint groups.
        parents=[{j:arm for j,h in enumerate(sets)
                 for arm,(a,b) in enumerate(zip(h,h[1:]))
                 if a.end()<=g[0].start()<b.start()} for g in sets]
        plans=[]
        for i in sorted(range(len(sets)),key=lambda i:-len(parents[i])):
            for arm in range(len(sets[i])-1):
                need={**parents[i],i:arm}
                plan=next((p for p in plans if all(p.get(k,v)==v for k,v in need.items())),None)
                if plan is None:
                    plan={}
                    plans.append(plan)
                plan.update(need)
        if len(plans)>12:continue
        views=[]
        for plan in plans:
            node,edits=variant(sets,[plan.get(i,0) for i in range(len(sets))])
            if node.has_error:break
            views.append((node,edits))
        else:
            root,edits=views[0]
            edits.alternates=views[1:]
            return root,edits

def parse(text,headers=()):
    objc=bool(re.search(r'(?m)^\s*(?:\w+\s+)?@(?:interface|implementation|class|protocol|property|end)\b',text))
    lang=grammar(objc)
    if not lang:return
    from tree_sitter import Parser
    engine=Parser(lang)
    # Translation phase 2 supplies a final newline for the last directive.
    if text and not text.endswith('\n'):text+='\n'
    root=engine.parse(text.encode()).root_node
    if not root.has_error:return root,[],objc
    projected,changes=projection(text,objc,headers)
    adjusted=engine.parse(projected.encode()).root_node if changes else root
    if adjusted.has_error and '#' in projected:
        result=conditionals(engine,text,projected,changes)
        if result:return *result,objc
    if adjusted.has_error and len(list(errors(root)))<=len(list(errors(adjusted))):return root,[],objc
    return adjusted,changes,objc


def syntax_rows(root,changes,rows,parent,text,offset):
    """Retain named syntax nodes, physical terminals, and projected tokens."""
    from bisect import bisect_right
    skipped=sorted((a,b) for a,b,k in changes if k=='AlternativeBranch')
    def selected(a,b):
        j=bisect_right(skipped,(a,len(text)))-1
        return j<0 or b>skipped[j][1]
    extra=sorted((a,b,k) for a,b,k in changes if k!='AlternativeBranch' and selected(a,b))
    starts=[a for a,_,_ in extra]
    children={}
    stack=[(parent,n,root.field_name_for_child(i)) for i,n in reversed(list(enumerate(root.children)))]
    while stack:
        owner,n,field=stack.pop()
        a,b=offset(n.start_byte),offset(n.end_byte)
        slot=bisect_right(starts,a)-1
        if slot>=0 and b<=extra[slot][1]:continue
        idx=len(rows)
        attrs={'identifierLoc':text[a:b]} if n.type.endswith('identifier') else {}
        rows.append([owner,n.type,field or ('syntax' if n.is_named else 'token'),a,b,attrs])
        children.setdefault(owner,[]).append(idx)
        stack.extend((idx,c,n.field_name_for_child(i)) for i,c in reversed(list(enumerate(n.children))))
    # The replacement contains no new user spelling. Attach the real tokens
    # under their smallest enclosing syntax node, including macro arguments.
    for a,b,k in extra:
        owner=parent
        while owner in children:
            candidates=children[owner]
            i=bisect_right(candidates,a,key=lambda j:rows[j][3])-1
            if i<0 or rows[candidates[i]][4]<b:break
            owner=candidates[i]
        idx=len(rows)
        rows.append([owner,k,'extension',a,b])
        for t in LEX.finditer(text,a,b):
            rows.append([idx,'Token','spelling',t.start(),t.end()])

def source_view(original):
    text=original.text
    try:
        result=parse(text,original.headers)
    except (ImportError,OSError,ValueError):return
    if not result:return
    root,changes,objc=result
    # No recovery nodes accepted. A failure leaves the old diagnostics
    # and the original editor tree intact.
    if root.has_error:return
    views=[(root,changes),*getattr(changes,'alternates',())]
    physical=Offsets(text)
    def offsets(value):return physical(min(value,physical.size))
    rows=[[-1,'TranslationUnit','',0,len(text)]]
    for i,(part,edits) in enumerate(views):
        parent=0
        if len(views)>1:
            parent=len(rows)
            rows.append([0,'ConditionalView','variant',0,len(text),{'view':i+1}])
        syntax_rows(part,[(a,min(b,len(text)),k) for a,b,k in edits],rows,parent,text,offsets)
    if len(rows)==1 and text.strip():return
    notes=[d for d in original.diagnostics if d['category'] in ('include','warning')
           or d['message'].lstrip().startswith(('#error','#warning'))]
    return dict(frontend='tree-sitter-'+('objc' if objc else 'cpp'),nodes=rows,
                diagnostics=[],notes=notes,adaptations=dict(extensions=len(changes),views=len(views),sourceOnly=True))
