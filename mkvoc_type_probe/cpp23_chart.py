"""Bounded on-demand parser for C++23 Annex A. No name lookup or evaluation.

Keep one derivation per (symbol, start, end). Unresolved C++ ambiguities
therefore never claim to be bindings. The ordinary editor AST is unchanged.
"""
from collections import defaultdict
from dataclasses import dataclass
from cpp23_grammar import grammar,Rule
from cpp23_tokens import (tokenize, char_match, special_match, DIRECTIVES,
                          KEYWORDS, RAW, Token, ALTERNATIVE, STRING, HEADER, SPLICE, string_parts)


@dataclass(slots=True)
class Branch:
    name: str
    choice: int
    start: int
    end: int
    children: tuple


class SyntaxFailure(ValueError):
    pass


SPECIFIERS = frozenset(('decl-specifier-seq','type-specifier-seq','defining-type-specifier-seq'))


def type_categories(nodes):
    """Collect only top-level type specifiers, never types inside a template-id."""
    stack = list(nodes)
    while stack:
        n = stack.pop()
        if isinstance(n,Token):
            continue
        if n.name in SPECIFIERS or n.name in ('decl-specifier','defining-type-specifier','type-specifier'):
            stack.extend(n.children)
        elif n.name=='simple-type-specifier':
            yield 'builtin' if isinstance(n.children[0],Token) else 'named'
        elif n.name in ('elaborated-type-specifier','typename-specifier','class-specifier','enum-specifier'):
            yield 'named'


def conflicting_types(children):
    # A name after an established type starts the declarator. Keep legal
    # combinations such as unsigned long int, const T, and T const.
    types = list(type_categories(children))
    return len(types)>1 and 'named' in types


def physical_lexeme(g,text,t,word,budget):
    """Graft the actual lexical derivation, including suffixes and escapes.
    Only the outer token may cross the gap of a physical line splice.
    """
    root = recognize(g,t.value,word,budget)
    if t.start==0 and t.end==len(t.value):
        return root
    offsets = None
    if t.end-t.start!=len(t.value):
        offsets = []
        prev = t.start
        for m in SPLICE.finditer(text,t.start,t.end):
            offsets.extend(range(prev,m.start()))
            prev = m.end()
        offsets.extend(range(prev,t.end))
        if len(offsets)!=len(t.value):
            return Branch(word,root.choice,t.start,t.end,(t,))
    stack = [(root,False)]
    items = []
    while stack:
        current,visited = stack.pop()
        if isinstance(current,Branch) and current.children and not visited:
            stack.append((current,True))
            stack.extend((c,False) for c in reversed(current.children))
            continue
        a,b = t.start+current.start,t.start+current.end
        if offsets and a<b:
            a,b = offsets[current.start],offsets[current.end-1]+1
        if isinstance(current,Token):
            items.append(Token(current.value,a,b,current.category))
        else:
            count = len(current.children)
            children = tuple(items[-count:]) if count else ()
            if count:
                del items[-count:]
            items.append(Branch(current.name,current.choice,a,b,children))
    return items[0]


class Budget:
    def __init__(self,limit):
        self.limit = limit
        self.count = 0

    def spend(self):
        self.count += 1
        if self.count>self.limit:
            raise OverflowError(f'Exceeded {self.limit} grammar states. Select a smaller source range.')


def admissible(name,t,pp):
    if name=='identifier':
        return t.category=='name' and (pp or t.value not in KEYWORDS)
    if name=='literal':
        return t.category in ('number','quoted') or t.value in ('true','false','nullptr')
    if name=='header-name':
        return t.category in ('header','quoted')
    if name=='preprocessing-token':
        return t.category!='newline'
    return t.category=='quoted'


def parse(text,goal,limit=350000,alternative=None):
    g = grammar()
    if goal not in g.rules:
        raise ValueError(f'Unknown production {goal}')
    if alternative is not None and not 1<=alternative<=len(g.rules[goal]):
        raise ValueError(f'No alternative {alternative} for {goal}')
    budget = Budget(limit)
    return recognize(g,text,goal,budget,alternative),budget.count


def recognize(g,text,goal,budget,alternative=None,stream=None):
    lexical = goal in g.lexical
    pp = goal in g.preprocessor
    if lexical:
        n = len(text)
        if goal=='raw-string' and not RAW.fullmatch('R'+text):
            raise SyntaxFailure('Invalid raw string delimiter')
        if goal=='identifier' and (text in KEYWORDS or text in ALTERNATIVE):
            raise SyntaxFailure('Keyword cannot be used as an identifier')
        if n>budget.limit:
            raise OverflowError('Lexical fragment exceeds grammar budget')
    else:
        # Angle brackets can alternatively be preprocessing tokens, e.g.
        # before macro expansion in the second form of __has_include.
        tokens = tokenize(text,pp,header_names=not pp) if stream is None else stream
        if goal in ('preprocessing-file','module-file'):
            # A leading license comment or white space before a module line
            # does not turn that module line into an ordinary text-line.
            first = next((i for i,t in enumerate(tokens) if t.category!='newline'),len(tokens))
            if 0<first<len(tokens) and tokens[first].value in ('module','export'):
                tokens = tokens[first:]
        if pp and goal in ('preprocessing-file','module-file') and tokens and tokens[-1].category!='newline':
            tokens.append(Token('\n',len(text),len(text),'newline'))
        n = len(tokens)
        if n>budget.limit//2:
            raise OverflowError('Token stream exceeds grammar budget')
        contextual = set()
        for i,t in enumerate(tokens[:-1]):
            if t.value not in ('module','import'):
                continue
            j = i-1 if i and tokens[i-1].value=='export' else i
            if j and tokens[j-1].value not in (';','\n') and '\n' not in text[tokens[j-1].end:tokens[j].start]:
                continue
            following = tokens[i+1]
            if following.category in ('name','header') or following.value in (':',';') or (
                    t.value=='import' and (following.value=='<' or following.category=='quoted')):
                contextual.add(i)

    # Store only reachable columns. Dotted items keep short tuples of children
    # and refer to shared completed branches, even for left-recursive lists.
    pending = defaultdict(dict)
    waiting = defaultdict(list)
    def enqueue(j,r,d,a,children):
        key = r,d,a
        items = pending[j]
        if key not in items:
            budget.spend()
            items[key] = children
            if j==pos:
                agenda.append((key,children))

    def scan(word,i):
        if lexical:
            length = (char_match(word,text,i) if word.startswith('$') else
                      len(word) if text.startswith(word,i) else 0)
            if length:
                return i+length,Token(text[i:i+length],i,i+length,'character')
        else:
            t = tokens[i]
            if word=='>>' and t.category=='shift':
                return i+2,Token(word,t.start,tokens[i+1].end,'punct')
            if word==t.value or (word.startswith('$') and special_match(word,tokens,i)):
                return i+1,t
        return None

    pos = -1
    for rule in g.rules[goal]:
        if alternative is None or rule.number==alternative:
            enqueue(0,rule,0,0,())
    farthest = 0
    expected = set()
    for pos in range(n+1):
        if pos not in pending:
            continue
        farthest = pos
        expected.clear()
        agenda = list(pending[pos].items())
        predicted,done = set(),set()
        checked = {}
        nullable = {}
        offset = pos if lexical else tokens[pos].start if pos<n else (
            tokens[-1].end if stream else len(text))
        # The agenda grows during iteration. Only a newly completed span needs
        # to wake up its callers. Later waiters can only miss epsilon spans.
        for (rule,dot,start),children in agenda:
            name = rule.name
            if dot==len(rule.atoms):
                is_root = (pos==n and start==0 and name==goal and
                           (alternative is None or rule.number==alternative))
                if (name,start) in done and not is_root:
                    continue
                a,b = (children[0].start,children[-1].end) if children else (offset,offset)
                if lexical and name=='raw-string' and not RAW.fullmatch('R'+text[a:b]):
                    continue
                if not lexical and name in SPECIFIERS and len(children)>1 and conflicting_types(children):
                    continue
                node = Branch(name,rule.number,a,b,children)
                if is_root:
                    return node
                done.add((name,start))
                if start==pos:
                    nullable[name] = node
                for parent,d,s,prev in waiting.get((start,name),()):
                    enqueue(pos,parent,d+1,s,prev+(node,))
                continue
            word,nt,optional = rule.atoms[dot]
            if optional:
                enqueue(pos,rule,dot+1,start,children)
            if nt and not lexical and word in g.lexical:
                expected.add(word)
                if pos>=n:
                    continue
                t = tokens[pos]
                if word=='identifier' and pos in contextual:
                    continue
                if word=='preprocessing-token' and name=='pp-tokens' and pos in contextual:
                    continue
                end = pos+1
                if pp and word=='header-name' and t.value=='<':
                    match = HEADER.match(text,t.start)
                    if not match:
                        continue
                    while end<n and tokens[end-1].end<match.end():
                        end += 1
                    if tokens[end-1].end!=match.end():
                        continue
                    t = Token(match[0],t.start,match.end(),'header')
                if not admissible(word,t,pp or name in ('attribute-token','attribute-scoped-token')):
                    continue
                if word=='preprocessing-token' and t.category=='shift':
                    end += 1
                    t = Token('>>',t.start,tokens[pos+1].end,'punct')
                if word in ('literal','string-literal','user-defined-string-literal','header-name'):
                    if not pp and word!='header-name' and t.category=='quoted' and STRING.match(t.value):
                        while end<n and tokens[end].category=='quoted' and STRING.match(tokens[end].value):
                            end += 1
                        if end>pos+1:
                            parts = tuple(tokens[pos:end])
                            try:
                                _,suffix = string_parts([part.value for part in parts])
                            except ValueError:
                                continue
                            if word!='literal' and bool(suffix)!=(word=='user-defined-string-literal'):
                                continue
                            try:
                                if 'literal-parts' not in checked:
                                    checked['literal-parts'] = tuple(physical_lexeme(g,text,p,
                                        'user-defined-string-literal' if p.value.rpartition('"')[2]
                                        else 'string-literal',budget) for p in parts)
                            except SyntaxFailure:
                                continue
                            leaf = Branch(word,0,t.start,parts[-1].end,checked['literal-parts'])
                            enqueue(end,rule,dot+1,start,children+(leaf,))
                            continue
                    # Check spelling once for all grammar paths at this position.
                    if word not in checked:
                        try:
                            checked[word] = physical_lexeme(g,text,t,word,budget)
                        except SyntaxFailure:
                            checked[word] = 0
                    if not checked[word]:
                        continue
                leaf = checked.get(word) or Branch(word,0,t.start,t.end,(t,))
                enqueue(end,rule,dot+1,start,children+(leaf,))
            elif nt:
                if pp and pos<n:
                    if word=='text-line' and tokens[pos].value=='#':
                        continue
                    if word=='conditionally-supported-directive' and tokens[pos].value in DIRECTIVES:
                        continue
                waiting[pos,word].append((rule,dot,start,children))
                if word not in predicted:
                    predicted.add(word)
                    for prod in g.rules[word]:
                        enqueue(pos,prod,0,pos,())
                    if pp and word=='primary-expression' and pos<n:
                        special = {'defined':'defined-macro-expression','__has_include':'has-include-expression',
                                   '__has_cpp_attribute':'has-attribute-expression'}.get(tokens[pos].value)
                        if special:
                            enqueue(pos,Rule(word,0,((special,True,False),)),0,pos,())
                if word in nullable:
                    enqueue(pos,rule,dot+1,start,children+(nullable[word],))
            elif pos<n and (match:=scan(word,pos)):
                end,leaf = match
                enqueue(end,rule,dot+1,start,children+(leaf,))
            else:
                expected.add(word)
        del pending[pos]
    offset = farthest if lexical else tokens[farthest].start if farthest<n else (
        tokens[-1].end if stream else len(text))
    message = ', '.join(sorted(expected)[:12]) or 'end of input'
    raise SyntaxFailure(f'{goal} at offset {offset}, expected {message}')


def grammar_tree(text,goal,path,start=0,end=None,alternative=None,limit=350000,editor=None,recover=False):
    from cpp_ast import Tree,ParseError
    if end is None:
        end = len(text)
    if not 0<=start<=end<=len(text):
        raise ParseError('Invalid grammar range')
    errors = []
    try:
        try:
            root,count = parse(text[start:end],goal,limit,alternative)
        except SyntaxFailure:
            if not recover or goal!='translation-unit' or alternative is not None:
                raise
            from cpp23_recovery import recover as recover_declarations
            root,count,errors = recover_declarations(text[start:end],limit)
    except (ValueError,OverflowError) as exc:
        raise ParseError(str(exc)) from exc
    spans = defaultdict(list)
    if editor:
        for item in editor.root.walk():
            if item.start>=start and item.end<=end:
                spans[item.start,item.end].append(item.kind)
    rows = []
    stack = [(-1,root)]
    while stack:
        parent,item = stack.pop()
        a,b = start+item.start,start+item.end
        if isinstance(item,Token):
            rows.append([parent,'terminal','terminal',a,b,dict(category=item.category,value=item.value)])
            continue
        attrs = dict(alternative=item.choice) if item.choice else (
            dict(preprocessing=True) if item.name=='primary-expression' else dict(lexical=True))
        if not item.choice and item.name in ('translation-unit','error-declaration'):
            attrs = dict(recovered=True)
        if (a,b) in spans:
            attrs['sameRange'] = spans[a,b]
        if parent<0:
            attrs['states'] = count
        idx = len(rows)
        rows.append([parent,item.name,'production',a,b,attrs])
        stack.extend((idx,child) for child in reversed(item.children))
    tree = Tree(str(path),text,dict(offsets=True,nodes=rows,version='N4950',wrapped=False,
                headers={},adaptations={},fixes=[0,0],diagnostics=[]))
    for a,b,message in errors:
        pts = [tree.location(start+pos) for pos in (a,b)]
        tree.diagnostics.append(dict(category='syntax',message=message,
                                     span=[v for pt in pts for v in (pt['line'],pt['column'])]))
    return tree
