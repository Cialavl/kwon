"""On-demand navigation inside a conditional branch or a discarded macro argument."""
import re
from bisect import bisect_right
import sys
from cpp_ast import ParseError
from cpp23_syntax import LEX
from cpp_symbols import Unit, name_start

DIRECTIVE = re.compile(r'(?m)^[ \t]*#\s*(if|ifdef|ifndef|elif|else|endif)\b[^\r\n]*')
MACRO = re.compile(r'(?m)^[ \t]*#[ \t]*define[ \t]+(\w+)\(')


def active_branch(text,offset):
    # Preserve offsets, and force only the enclosing chain. Never expose
    # these declarations to indexing or to queries in the active buffer.
    stack = []
    for directive in DIRECTIVE.finditer(text,0,offset):
        op = directive[1]
        if op.startswith('if'):
            stack.append([directive])
        elif not stack:
            continue
        elif op=='endif':
            stack.pop()
        else:
            stack[-1].append(directive)
    changes = []
    for chain in stack:
        for i,directive in enumerate(chain):
            if directive[1]=='else':
                continue
            new = ('#elif ' if i else '#if ')+str(int(i==len(chain)-1))
            if len(new)>len(directive[0]) or directive[0].endswith('\\'):
                return ()
            changes.append((directive.start(),directive.end(),new.ljust(len(directive[0]))))
    return tuple(changes)


def discarded_argument(u,offset):
    if not hasattr(u,'source_arguments'):
        macros = set(MACRO.findall(u.tree.text))
        stack,previous = [],None
        result = {}
        if macros:
            for token in LEX.finditer(u.tree.text):
                word = token[0]
                if word.startswith(('//','/*')):
                    continue
                if word=='(':
                    stack.append(previous in macros or bool(stack and stack[-1]))
                elif word==')' and stack:
                    stack.pop()
                elif (stack and stack[-1] and word.isidentifier() and previous not in ('.','>',':')):
                    result[token.start()] = word
                previous = word
        u.source_arguments = result
    return u.source_arguments.get(offset)


def lookup(project,u,offset):
    text = u.tree.text
    if '#' not in text or offset in u.declarations:
        return []
    word = discarded_argument(u,offset)
    if word:
        hits = project.index.lookup(u,u.scope_at(offset),offset,word)
        if len(hits)==1 and hits[0].kind in ('variable','parameter','binding','template'):
            return [hits[0].location()]
    if getattr(u,'header_verified',False) or getattr(u,'variant_views',None):
        # Rewriting a proven active #if chain could expose an excluded declaration.
        return []
    alt = branch_unit(project,u,offset)
    if not alt:
        return []
    for node in alt.node_at(offset):
        if (node.kind in ('NameId','SimpleTemplateId') and name_start(node)==offset and
                node.name and text.startswith(node.name,offset)):
            hits = project.index.resolve(alt,node)
            if len(hits)==1 and hits[0].start!=offset:
                return [hits[0].location()]
    return []


def branch_unit(project,u,offset):
    text = u.tree.text
    # The branch selection is constant between complete control directives.
    # Parsing a truncated #if would manufacture one alternate AST per token
    # in the directive. Such uses belong to preprocessing, not C++ NameIds.
    if not hasattr(u,'branch_boundaries'):
        u.branch_boundaries=tuple(p for m in DIRECTIVE.finditer(text) for p in m.span())
        u.branch_edits={}
    index=bisect_right(u.branch_boundaries,offset)
    if index%2 or index==0:return None
    if index not in u.branch_edits:
        u.branch_edits[index]=active_branch(text,u.branch_boundaries[index-1])
    changes=u.branch_edits[index]
    if not changes:
        return None
    if not hasattr(u,'branch_views'):
        u.branch_views = {}
        u.branch_failures = {}
    if changes in u.branch_failures:return None
    cache = u.branch_views
    if changes not in cache:
        buf = list(text)
        for a,b,value in changes:
            buf[a:b] = value
        try:
            alt = Unit(project.parser.parse(''.join(buf),u.path),u.path)
        except (ParseError,RecursionError) as exc:
            # A broken alternate view must not restart the parser on every
            # token. A new document version builds a new unit and retries.
            u.branch_failures[changes]=str(exc)[:300]
            line=text.count('\n',0,changes[-1][0])+1
            print(f'Inactive branch {u.path}:{line} {u.branch_failures[changes]}',file=sys.stderr)
            return None
        if len(cache)>=3:
            cache.pop(next(iter(cache)))
        cache[changes] = alt
    return cache[changes]
