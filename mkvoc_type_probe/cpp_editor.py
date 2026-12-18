"""Source declarations shared by native document symbols and semantic tokens."""
from collections import defaultdict
import re
from cpp_symbols import ancestry,child,span

# Bit order must match the VS Code legend. Keep declaration in bit zero.
DECL,DEFINITION,READONLY,STATIC,LOCAL = (1,2,4,8,16)
KINDS = {
    'namespace':('namespace','Namespace'), 'namespace alias':('namespace','Namespace'),
    'alias':('type','Class'), 'enum':('enum','Enum'), 'enumerator':('enumMember','EnumMember'),
    'type parameter':('typeParameter','TypeParameter'), 'template':('typeParameter','TypeParameter'),
    'concept':('interface','Interface'), 'variable':('variable','Variable'),
    'binding':('variable','Variable'), 'parameter':('parameter','Variable'),
    'field':('property','Field'), 'capture':('variable','Variable'), 'module':('namespace','Module')
}
LOCAL_SCOPES = {'function','block','prototype'}
HIDDEN = {'type parameter','template','capture','parameter'}
CONTAINERS = {'NamespaceDefinition','ClassSpecifier','EnumSpecifier'}
LOCAL_NODES = {'FunctionDefinition','LambdaExpression','CompoundStatement','RequiresExpression',
               'FunctionDeclaratorChunk','ParameterDeclaration','StatementExpression'}


def owner_kind(s,index):
    if s.scope.kind=='class':
        return 'class'
    if not s.scope.path or s.scope.node is not s.node:
        return s.scope.kind
    *prefix,name = s.scope.path
    for unit in index.visible(s.unit) if index else (s.unit,):
        for candidate in unit.table.get(tuple(prefix),{}).get(name,()):
            if candidate.kind in ('class','namespace','forward'):
                return 'namespace' if candidate.kind=='namespace' else 'class'
    return 'unknown'


def classification(s,index=None):
    if s.kind=='function':
        if owner_kind(s,index)=='class':
            ctor = s.scope.path[-1:]==(s.name,)
            return 'method','Constructor' if ctor else 'Method'
        return 'function','Function'
    if s.kind in ('class','forward'):
        first = s.node.tree.text[s.node.start:s.node.start+16].lstrip().partition(' ')[0]
        if re.match(r'(?:struct|union)\b',first):
            return 'struct','Struct'
        if re.match(r'enum\b',first):
            return 'enum','Enum'
        return 'class','Class'
    if s.kind in ('variable','field') and any(t.kind=='TypedefSpecifier' for t in s.node.by_role('declSpecifierList')):
        return 'type','Class'
    return KINDS.get(s.kind,(None,None))


def modifiers(s):
    flags = DECL
    if s.node.kind=='FunctionDefinition' or s.kind in ('class','enum','concept'):
        flags |= DEFINITION
    if s.scope.kind in LOCAL_SCOPES and s.kind in ('variable','binding','capture'):
        flags |= LOCAL
    spec = {n.text for n in s.node.by_role('declSpecifierList')}
    if 'static' in spec:
        flags |= STATIC
    if s.kind=='enumerator' or s.kind in ('variable','field','parameter','binding') and (
            'constexpr' in spec or 'const' in spec and '*' not in s.node.tree.text[s.node.start:s.start]):
        flags |= READONLY
    return flags


def compact(text):
    return ' '.join(text.split())[:110]


def declarator(s):
    n = s.node
    for init in n.by_role('initDeclaratorList'):
        if init.start<=s.start<init.end:
            return child(init,'declarator')
    return child(n,'declarator')


def describe(s):
    n = s.node
    name = s.name
    if s.kind=='function':
        decl = declarator(s)
        ident = child(child(decl,'coreDeclarator'),'declaratorId')
        prefix = child(ident,'nestedNameSpecifier')
        if prefix:
            name = compact(prefix.text)+name
        chunk = child(decl,'declaratorChunkList')
        suffix = compact(chunk.text) if chunk else ''
        prefix = compact(n.tree.text[n.start:decl.start]) if decl else ''
        return name,suffix+(' → '+prefix if prefix else '')
    if s.kind in ('field','variable','binding'):
        decl = declarator(s)
        detail = ' '.join(t.text for t in n.by_role('declSpecifierList'))
        if decl:
            detail += ' '+n.tree.text[decl.start:s.start]
        return name,compact(detail)
    if s.kind in ('class','enum'):
        head = n.tree.text[s.end:min(n.end,s.end+180)].partition('{')[0]
        return name,compact(head.lstrip(' :\t\r\n'))
    if s.kind=='alias':
        return name,compact(n.text.partition('=')[2].rstrip(';'))
    if s.kind=='forward':
        return name,'forward'
    if s.kind=='enumerator':
        return name,compact(n.text.partition('=')[2])
    return name,''


def extent(s):
    n = s.node
    while n.parent and n.parent.kind in ('TemplateDeclaration','ExportDeclaration','SimpleDeclaration'):
        if n.parent.kind=='SimpleDeclaration' and n.parent.by_role('initDeclaratorList') and s.start<n.end:
            break
        n = n.parent
    a,b = min(n.start,s.start),max(n.end,s.end)
    if s.kind=='namespace' and s.scope.node.parent==s.node:
        a = s.start
    # Attach a preceding reflected attribute to the declaration, not the identifier.
    a = getattr(s.unit.tree,'annotation_starts',{}).get(a,a)
    return a,b


def symbol_item(tree,name,kind,detail,a,b,x,y):
    return dict(name=name,kind=kind,detail=detail,range=span(tree,a,b),
                selectionRange=span(tree,x,y),children=[])


def destructors(u):
    for node in u.binding_tree.root.walk('DestructorId'):
        if not node.parent or node.parent.role!='declaratorId':
            continue
        owner = next((n for n in ancestry(node) if n.kind in ('FunctionDefinition','SimpleDeclaration')),None)
        if owner and node.text.isidentifier():
            yield node,owner


def outline(index,u):
    tree = u.tree
    groups = defaultdict(list)
    parents = {}
    roots = []
    def attach(node,x,item):
        parent = next((n for n in ancestry(node.parent) if n.kind in CONTAINERS|LOCAL_NODES),None)
        if parent and parent.kind in LOCAL_NODES:
            return
        groups[parent].append((x,item))
    for s in sorted(u.declarations.values(),key=lambda s:s.start):
        if s.kind in HIDDEN or s.scope.kind in LOCAL_SCOPES or s.start>=s.end:
            continue
        if any(n.kind in LOCAL_NODES for n in ancestry(s.node.parent)):
            continue
        _,kind = classification(s,index)
        if not kind or tree.text[s.start:s.end]!=s.name:
            continue
        a,b = extent(s)
        name,detail = describe(s)
        if kind=='Variable' and modifiers(s)&READONLY:
            kind = 'Constant'
        item = symbol_item(tree,name,kind,detail,a,b,s.start,s.end)
        if s.node in parents:
            # namespace a::b has one NamespaceDefinition with two physical names.
            parents[s.node]['children'].append(item)
        else:
            attach(s.node,s.start,item)
        if s.node.kind in CONTAINERS:
            parents[s.node] = item
    for name,node,declared in u.module_sites:
        module = child(node,'moduleName')
        if not declared or not module or module.start in u.declarations:
            continue
        partition = child(node,'modulePartition')
        end = partition.end if partition else module.end
        attach(node,module.start,symbol_item(tree,tree.text[module.start:end],'Module','',
                                            node.start,node.end,module.start,end))
    for node,owner in destructors(u):
        if any(n.kind in LOCAL_NODES for n in ancestry(owner.parent)):
            continue
        x = node.start
        a = tree.text.rfind('~',max(0,x-24),x)
        if a<0:
            continue
        name = (child(node.parent,'nestedNameSpecifier').text if child(node.parent,'nestedNameSpecifier') else '')+'~'+node.text
        attach(owner,x,symbol_item(tree,name,'Method','()',min(a,owner.start),owner.end,x,node.end))
    # Unnamed scopes still own their members. Select the keyword in the editor.
    for n in u.binding_tree.root.walk():
        if n.kind not in CONTAINERS or n in parents or any(p.kind in LOCAL_NODES for p in ancestry(n.parent)):
            continue
        match = re.match(r'(namespace|struct|union|class|enum)\b',n.text)
        if not match or n.name or child(n,'unqualifiedId'):
            continue
        key = match[1]
        kind = 'Struct' if key=='union' else key.title()
        item = symbol_item(tree,'('+key+')',kind,'',n.start,n.end,n.start,n.start+len(key))
        attach(n,n.start,item)
        parents[n] = item
    for n,children in groups.items():
        rows = parents[n]['children'] if n in parents else roots
        rows.extend(item for _,item in sorted(children,key=lambda pair:pair[0]))
    roots.sort(key=lambda item:tuple(item['selectionRange']['start'].values()))
    return roots
