"""Source-mapped C++23 syntax adaptations for the pinned WASM parser."""
from bisect import bisect_right
from collections import Counter
from pathlib import Path
import re
from cpp_environment import environment,header_directives,sources
from cpp23_phases import Phases,digraphs


# Locate a few token sequences the underlying dialect does not consume. Skip
# comments and whole strings, including raw strings and user-defined suffixes.
LEX = re.compile(
    r'//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)|'
    r'(?:u8|u|U|L)?R"(?P<delim>[^ ()\\\t\r\n]{0,16})\([\s\S]*?\)(?P=delim)"\w*|'
    r'(?:u8|u|U|L)?(?P<quote>["\x27])(?:\\[\s\S]|(?!(?P=quote))[^\\\n])*(?P=quote)\w*|'
    r'\w+|[^\s]')


def closing(words,start,left,right):
    depth = 0
    for j in range(start,len(words)):
        depth += (words[j]==left)-(words[j]==right)
        if depth==0:
            return j
    return len(words)


def placeholder_constraints(words):
    """Concept-ids before auto or decltype(auto) may come from a header."""
    for end,word in enumerate(words):
        if end<3:
            continue
        if word!='auto' and words[end:end+4]!=['decltype','(','auto',')']:
            continue
        if words[end-1].isidentifier() and words[end-3:end-1]==[':',':']:
            start = end-1
            while start>=3 and words[start-2:start]==[':',':'] and words[start-3].isidentifier():
                start -= 3
            if start<end-1 and (not start or words[start-1]!='requires'):
                yield start,end
            continue
        if words[end-1]!='>':
            continue
        depth = 1
        start = end-2
        while start>=0 and depth:
            token = words[start]
            if token in (';','{','}'):
                break
            depth += (token=='>')-(token=='<')
            start -= 1
        if depth or start<0 or not words[start].isidentifier() or words[start]=='template':
            continue
        while start>=3 and words[start-2:start]==[':',':'] and words[start-3].isidentifier():
            start -= 3
        # A preceding #include <header> is not a concept-id on the
        # first declaration of the next line.
        if start and words[start-1] in ('requires','#'):
            continue
        yield start,end


def template_packs(tree,tokens,words,flags):
    # The WASM parser can stop the parameter at "class" and drop both
    # the ellipsis and the declared name. Only accept a complete pack.
    ends = {t.end():i+1 for i,t in enumerate(tokens)}
    for node in tree.root.walk('TemplateTypeParameter'):
        i = ends.get(node.end)
        if (not i or node.name or words[i-1] not in ('class','typename') or
                words[i:i+3]!=['.','.','.'] or tokens[i+2].end()-tokens[i].start()!=3):
            continue
        j = i+3
        named = j<len(words) and words[j].isidentifier()
        if named:
            j += 1
        if j>=len(words) or words[j] not in (',','>'):
            continue
        node.kind = 'TemplatePackTypeParameter'
        node.end = tokens[j-1].end()
        node.attrs['ellipsisLoc'] = '...'
        if named:
            node.attrs['identifierLoc'] = words[j-1]
        flags['template_template_pack'] += 1


def file_bindings(parser,path,text,words,tokens):
    """The frontend recognizes decomposition declarations only inside a block."""
    depth = 0
    for i,word in enumerate(words):
        depth += (word=='{')-(word=='}')
        if depth or word!='auto':
            continue
        first = i
        while first and words[first-1] in ('static','thread_local','const','volatile'):
            first -= 1
        if (first and words[first-1] not in (';','}') and
                '\n' not in text[tokens[first-1].end():tokens[first].start()]):
            continue
        j = i+1
        while j<len(words) and words[j]=='&':
            j += 1
        if words[j:j+1]!=['['] or words[j+1:j+2]==['[']:
            continue
        j = closing(words,j,'[',']')+1
        if j>=len(words) or words[j] not in ('=','{','('):
            continue
        while j<len(words) and words[j]!=';':
            j += 1
        if j==len(words):
            continue
        a,b = tokens[first].start(),tokens[j].start()
        prefix = 'void __binding(){'
        probe = parser._parse_raw(prefix+text[a:b+1]+'}',path)
        bindings = list(probe.root.walk('StructuredBindingDeclaration'))
        if (not probe.diagnostics and len(bindings)==1 and bindings[0].start==len(prefix)
                and bindings[0].end==len(prefix)+b+1-a):
            yield a,b,bindings[0],a-len(prefix)


def parenthesized_calls(parser,path,text,tree,flags):
    # A parenthesized callee followed by a braced argument can be parsed
    # as a cast, consuming the closing brace of the enclosing class.
    issues = {tree.offset(*d['span'][:2]) for d in tree.diagnostics
              if d['message']=='expected an expression'}
    if not any(i is not None and text[i:i+1]=='{' for i in issues):
        return tree
    tokens = [t for t in LEX.finditer(text) if not t[0].startswith(('//','/*'))]
    buf = list(text)
    names = set()
    for i,token in enumerate(tokens):
        if token.start() not in issues or token[0]!='{' or i<4:
            continue
        left,name,right,call = tokens[i-4:i]
        if (left[0],right[0],call[0])!=('(',')','(') or not name[0].isidentifier():
            continue
        buf[left.start()] = buf[right.start()] = ' '
        names.add(name.start())
    if not names:
        return tree
    result = parser._parse_raw(''.join(buf),path)
    if any(d['category']=='syntax' for d in result.diagnostics):
        return tree
    if not names.issubset(n.start for n in result.root.walk('CallExpression')):
        return tree
    result.text = text
    flags['parenthesized_call'] += len(names)
    return result


def parse_subscripts(parser,path,text,flags):
    tree = parser._parse_raw(text,path)
    if tree.diagnostics:
        tree = parenthesized_calls(parser,path,text,tree,flags)
    if not any(d['category']=='syntax' for d in tree.diagnostics):
        return tree
    # Retry only subscripts the parser already recognized but could not
    # finish, e.g. obj[{1},2] and obj[args...]. Function-call arguments
    # use the same initializer-list grammar. Require matching bounds.
    retry = {}
    # For an empty argument list even the error node's start can be missing.
    # Anchor on the actual diagnostic token and reparse as a zero-argument
    # call. Never discard a diagnostic without a successful structural parse.
    issues = {tree.offset(*d['span'][:2]) for d in tree.diagnostics
              if d['message']=='expected an expression'}
    empty = {}
    if issues and any(tree.root.walk('SubscriptExpression')):
        before = None
        for token in LEX.finditer(text):
            if token[0].startswith(('//','/*')):
                continue
            if token.start() in issues and token[0]==']' and before and before[0]=='[':
                empty[token.end()] = before.start()
            before = token
    for node in tree.root.walk('SubscriptExpression'):
        base = node.by_role('baseExpression')
        if not base:
            continue
        tokens = (m for m in LEX.finditer(text,base[0].end) if not m[0].startswith(('//','/*')))
        first = next(tokens,None)
        if not first or first[0]!='[':
            continue
        depth = 1
        for m in tokens:
            depth += (m[0]=='[')-(m[0]==']')
            if depth:
                continue
            inner = text[first.end():m.start()]
            if node.end<=m.end() and ('{' in inner or '...' in inner):
                retry[(node.start,m.end())] = first.start()
            break
    if not retry and not empty:
        return tree
    buf = list(text)
    for end,start in empty.items():
        buf[start],buf[end-1] = '(',')'
    for (_,end),start in retry.items():
        buf[start],buf[end-1] = '(',')'
    result = parser._parse_raw(''.join(buf),path)
    if any(d['category']=='syntax' for d in result.diagnostics):
        return tree
    calls = {(n.start,n.end):n for n in result.root.walk('CallExpression')}
    for end,start in empty.items():
        keys = [k for k,call in calls.items() if k[1]==end and k[0]<start
                and not call.by_role('expressionList')]
        if len(keys)!=1:
            return tree
        retry[keys[0]] = start
    if not retry.keys()<=calls.keys():
        return tree
    for key in retry:
        node = calls[key]
        node.kind = 'SubscriptExpression'
        for arg in node.by_role('expressionList'):
            arg.role = 'indexExpression'
    result.text = text
    if empty:
        flags['empty_subscript'] += len(empty)
    if len(retry)>len(empty):
        flags['subscript_initializer_list'] += len(retry)-len(empty)
    return result


def nested_declarators(parser,tree,flags):
    """Repair truncated '(name)' spans. A statement T(x); can have two
    syntactic readings. Keep both for subsequent scope/name lookup."""
    candidates = {}
    for node in reversed(list(tree.root.walk('NestedDeclarator'))):
        if node.text!='(' or len(node.by_role('declarator'))!=1:
            continue
        inner = node.one('declarator')
        token = next((m for m in LEX.finditer(tree.text,inner.end)
                      if not m[0].startswith(('//','/*'))),None)
        if not token or token[0]!=')':
            continue
        flags['nested_declarator_range'] += 1
        parent = node
        while parent and parent.end<token.end():
            parent.end = token.end()
            parent = parent.parent
        decl = node.parent
        while decl and decl.kind in ('Declarator','InitDeclarator','NestedDeclarator'):
            decl = decl.parent
        if (decl and decl.kind=='SimpleDeclaration' and decl.parent.kind=='DeclarationStatement'
                and len(decl.by_role('declSpecifierList'))==1
                and decl.one('declSpecifierList').kind=='NamedTypeSpecifier'
                and len(decl.by_role('initDeclaratorList'))==1 and decl.text.endswith(';')):
            # A macro expansion may map the two ends back to separate
            # directives. Such text is not a standalone expression and can
            # leave unmatched conditionals in the batched parser input.
            line=tree.text.rfind('\n',0,decl.start)+1
            if re.search(r'(?m)^[ \t]*#',tree.text[line:decl.end]):
                continue
            candidates[decl.start] = decl
    if not candidates:
        return
    # Amortize IPC by parsing all expression alternatives in one buffer.
    parts,offsets = [],{}
    cursor = 0
    for i,decl in enumerate(candidates.values()):
        prefix = f'auto __ast_expr_{i}(){{return '
        offsets[cursor+len(prefix)] = decl
        part = prefix+decl.text+'}\n'
        parts.append(part)
        cursor += len(part)
    probe = parser._parse_raw(''.join(parts),tree.path)
    for call in probe.root.walk('CallExpression'):
        decl = offsets.get(call.start)
        if (not decl or call.parent.kind!='ReturnStatement' or
                call.text!=decl.text[:-1].rstrip() or any(
                    d['span'][0]==call.line for d in probe.diagnostics)):
            continue
        delta = decl.start-call.start
        for n in call.walk():
            n.tree = tree
            n.start += delta
            n.end += delta
        statement = decl.parent
        statement.kind = 'AmbiguousStatement'
        statement.children.append(call)
        call.parent,call.role = statement,'expressionAlternative'
        flags['ambiguous_statement'] += 1


ANNOTATIONS = {'UCLASS','USTRUCT','UINTERFACE','UENUM','UPROPERTY','UFUNCTION','UMETA'}
GENERATORS = {'GENERATED_BODY','GENERATED_UCLASS_BODY','GENERATED_USTRUCT_BODY'}


def reflected(text,tokens,words):
    """Mask declaration annotations only. Preserve physical offsets, including CRLF."""
    starts,macros,edits = {},{},[]
    if not any(w in words for w in ('UCLASS','USTRUCT','UINTERFACE','UENUM','GENERATED_BODY')):
        return starts,macros,edits
    for i,w in enumerate(words[:-1]):
        if w not in ANNOTATIONS and w not in GENERATORS or words[i+1]!='(':
            continue
        a = tokens[i].start()
        if text[text.rfind('\n',0,a)+1:a].lstrip().startswith('#'):
            continue
        end = closing(words,i+1,'(',')')
        if end>=len(tokens):
            continue
        if w in ('UCLASS','USTRUCT','UINTERFACE','UENUM'):
            if end+1>=len(words) or words[end+1] not in ('class','struct','enum'):
                continue
            if end+2<len(words) and re.fullmatch(r'\w+_API',words[end+2]):
                macro = tokens[end+2]
                macros[macro.start()] = macro[0]
                edits.append((macro.start(),macro.end(),' '*len(macro[0])))
        if w in ANNOTATIONS and w!='UMETA' and end+1<len(tokens):
            starts[tokens[end+1].start()] = a
        macros[a] = w
        b = tokens[end].end()
        edits.append((a,b,re.sub(r'[^\r\n]',' ',text[a:b])))
    return starts,macros,edits


def adapted(parser,path,text,profile=None,vendor=None,*,replay=False,inherited="",spelling=False):
    """Apply changes for parsing only, then restore every returned range."""
    tokens = [m for m in LEX.finditer(text) if not m[0].startswith(('//','/*'))]
    words = [m[0] for m in tokens]
    changes,aliases,assumes,identifiers = [],[],[],{}
    front_attributes,extensions = [],[]
    constraints = []
    concepts = {words[i+1] for i,w in enumerate(words[:-1]) if w=='concept'}
    flags = Counter()
    headers = {}
    external = {}
    include_watch = {}
    fragment = (Path(path).suffix.lower()=='.inc' and words[:1]==['{']) or (
        any(s.lower() in ('.inl','.inc','.ipp') for s in Path(path).suffixes)
        and len(words)>=2 and words[0].startswith('"') and ',' in words
        and all(w.startswith('"') or (w==',' and words[i-1]!=',') for i,w in enumerate(words))
    )
    if fragment:
        # A braced initializer sequence cannot start a translation unit.
        # Parse its enclosing list and detach the synthetic declarator below.
        changes.extend(((0,0,'auto __kwon_values[] = {\n'),(len(text),len(text),'\n};')))
    changes.extend(digraphs(text))
    if changes:
        flags['digraph'] = len(changes)
    if replay or '#' in text or '_MSC_VER' in text or '%:' in text or (profile and profile.forced) or 'import <' in text or 'import "' in text:
        file = Path(path).absolute()
        profile = profile or environment(file)
        if replay:
            from cpp_fast_bind import prelude
            from cpp_fast_directives import replay as replay_directives
            from dataclasses import replace
            env=replace(profile,forced=()) if inherited else profile
            changes.append((0,0,profile.preamble()+prelude()+inherited))
            if not spelling:
                changes.extend(replay_directives(parser,file,text,tokens,env,headers,external,include_watch))
            flags['directive_replay']+=1
        else:
            changes.append((0,0,profile.preamble()))
            changes.extend(header_directives(sources().get(file,file),text,tokens,profile,headers,external,include_watch))
        flags['preprocessor_environment'] += 1

    phases = Phases(text,path,profile,tokens,words,changes,flags,identifiers)
    annotations,reflection,edits = reflected(text,tokens,words)
    if edits:
        changes.extend(edits)
        flags['reflection_annotations'] = len(edits)

    def mask(a,b):
        changes.append((a,b,re.sub(r'[^\r\n]',' ',text[a:b])))

    bindings = []
    if 'auto' in words and '[' in words:
        bindings = list(file_bindings(parser,path,text,words,tokens))
        for a,b,_,_ in bindings:
            mask(a,b)

    # The frontend may drop a constrained type parameter, or read a
    # qualified concept as the type of a non-type parameter. Keep an AST
    # for the constraint itself and restore its source positions below.
    placeholders = dict(placeholder_constraints(words))
    line_starts = [0]+[m.end() for m in re.finditer('\n',text)] if vendor else []
    for i,w in enumerate(words):
        if i in placeholders:
            j = placeholders[i]
            a,b = tokens[i].start(),tokens[j-1].end()
            mask(a,b)
            kind = 'AutoTypeSpecifier' if words[j]=='auto' else 'DecltypeAutoSpecifier'
            constraints.append((kind,tokens[j].start(),a,b))
            continue
        if w not in concepts and w!='std':
            continue
        j = i+1
        while j+2<len(words) and words[j:j+2]==[':',':'] and words[j+2].isidentifier():
            j += 3
        if w=='std' and words[j-1] not in (
                'integral','signed_integral','unsigned_integral','floating_point',
                'same_as','derived_from','convertible_to'):
            continue
        if words[j:j+1]==['<']:
            j = closing(words,j,'<','>')+1
        if j>=len(words) or i==0:
            continue
        a,b = tokens[i].start(),tokens[j-1].end()
        if words[j]=='auto' and words[i-1]!='requires':
            mask(a,b)
            constraints.append(('AutoTypeSpecifier',tokens[j].start(),a,b))
        elif words[j]==';' and words[i-2:i]==['-','>'] and (
                words[i-3:i-2]==['}'] or words[i-4:i-2]==['}','noexcept']):
            mask(tokens[i-2].start(),b)
            constraints.append(('CompoundRequirement',tokens[j].end(),a,b))
        elif (words[j].isidentifier() and words[j+1:j+2] in (['>'],[','],['='])
              and (words[i-2:i]==['template','<'] or words[i-1]==',')):
            changes.append((a,b,'class'))
            constraints.append(('TypenameTypeParameter',a,a,b))

    for i,w in enumerate(words):
        if tokens[i]['delim']:
            # The pinned lexer consumes the rest of the file for a nonempty
            # raw-string delimiter. Keep the prefix, suffix and source width.
            first = w.index('"')+1
            last = w.rindex('"')
            a = tokens[i].start()+first
            content = re.sub(r'[^\r\n]',' ',w[first+1:last-1])
            changes.append((a,tokens[i].start()+last,'('+content+')'))
            flags['raw_delimiter'] += 1
        if not w.isascii() and w.isidentifier():
            # Preserve distinct spellings in the parser, restore the original name below.
            code = '__u_'+w.encode().hex()
            while code in text:
                code += '_'
            identifiers[code] = w
            changes.append((tokens[i].start(),tokens[i].end(),code))
            flags['unicode_identifier'] += 1
        if w=='[' and i and words[i-1] in ('=','return','co_return','(',',','{',':','?') and words[i+1:i+2]!=['[']:
            # A front attribute belongs to the lambda call operator, not its function type.
            end = closing(words,i,'[',']')
            if words[end+1:end+2]==['<']:
                end = closing(words,end+1,'<','>')
            j = end+1
            while words[j:j+2]==['[','[']:
                last = closing(words,j,'[',']')
                if last==len(words):
                    break
                a,b = tokens[j].start(),tokens[last].end()
                mask(a,b)
                front_attributes.append((tokens[i].start(),a,b))
                j = last+1
            if j<len(words) and (words[j] in ('static','mutable','constexpr','consteval','noexcept')
                                 or words[j:j+2]==['-','>']):
                p = tokens[end].end()
                changes.append((p,p,'()'))
                flags['implicit_lambda_parameters'] += 1
        if vendor and w in vendor:
            a,b = tokens[i].span()
            line = bisect_right(line_starts,a)-1
            prefix = text[line_starts[line]:a]
            sites = vendor[w][-1]
            if not prefix.lstrip().startswith('#') and (sites is None or
                    (line,len(prefix.encode('utf-16-le'))//2) in sites):
                mask(a,b)
                extensions.append((a,b,vendor[w][0]))
        if w=='__declspec' and words[i+1:i+2]==['(']:
            last = closing(words,i+1,'(',')')
            if last>i+2 and last<len(words):
                a,b = tokens[i].start(),tokens[last].end()
                mask(a,b)
                extensions.append((a,b,'DeclspecSpecifier'))
        if w in ('__cdecl','__stdcall','__fastcall','__vectorcall','__thiscall'):
            a,b = tokens[i].span()
            mask(a,b)
            extensions.append((a,b,'CallingConventionSpecifier'))
        if w=='using' and i>=2 and words[i-1]=='(' and (
                words[i-2] in ('if','switch','for') or words[i-3:i-1]==['if','constexpr']):
            if i+2>=len(words) or words[i+2]!='=':
                continue
            depth = 0
            for j in range(i+3,len(tokens)):
                if words[j]==';' and not depth:
                    begin,end = tokens[i].start(),tokens[j].start()
                    aliases.append((begin,end))
                    mask(begin,end)
                    flags['init_alias'] += 1
                    break
                depth += int(words[j] in ('(','[','{'))-int(words[j] in (')',']','}'))
                if depth<0:
                    break
        if w=='assume' and words[i-2:i]==['[','['] and words[i+1:i+2]==['(']:
            depth = 1
            for j in range(i+2,len(words)):
                depth += (words[j]=='(')-(words[j]==')')
                if not depth:
                    if words[j+1:j+4]==[']',']',';']:
                        assumes.append((tokens[i-2].start(),tokens[i+1].end(),
                                        tokens[j].start(),tokens[j+3].start()))
                    break
    # Emit an offset map only when the input actually changed.
    edits = []
    if changes:
        segments = []
        prev = delta = 0
        for a,b,s in sorted(changes,key=lambda x:x[:2]):
            if a<prev:  # e.g. identifier inside an alias reparsed separately
                continue
            segments.extend((text[prev:a],s))
            edits.append((a+delta,a+delta+len(s),a,b))
            prev = b
            delta += len(s)-(b-a)
        segments.append(text[prev:])
        tree = parse_subscripts(parser,path,''.join(segments),flags)
        starts = [item[0] for item in edits]
        def original(pos):
            k = bisect_right(starts,pos)-1
            if k<0:
                return pos
            start,end,a,b = edits[k]
            return a+min(pos-start,b-a) if pos<end else b+pos-end
        for node in tree.root.walk():
            node.start,node.end = original(node.start),original(node.end)
            for key,value in node.attrs.items():
                node.attrs[key] = identifiers.get(value,value)
        spans = [[tree.offset(*d['span'][:2]),tree.offset(*d['span'][2:])] for d in tree.diagnostics]
        tree.text = text
        tree.starts = [0]+[m.end() for m in re.finditer('\n',text)]
        for d,positions in zip(tree.diagnostics,spans):
            if None not in positions:
                pts = [tree.location(original(p)) for p in positions]
                d['span'] = [v for pt in pts for v in (pt['line'],pt['column'])]
    else:
        tree = parse_subscripts(parser,path,text,flags)

    def graft(node,parent,offset,role,replace=True):
        for sub in node.walk():
            sub.tree = tree
            sub.start += offset
            sub.end += offset
        node.parent,node.role = parent,role
        if replace:
            parent.children = [node]
        else:
            parent.children.append(node)
            parent.children.sort(key=lambda n:n.start)

    def fail(pos,message):
        loc = tree.location(pos)
        tree.diagnostics.append(dict(category='syntax',message=message,
                                     span=[loc['line'],loc['column']]*2))

    phases.attach(tree,flags,fail)
    if constraints:
        targets = {(n.kind,n.end if n.kind=='CompoundRequirement' else n.start):n
                   for n in tree.root.walk() if n.kind in
                   ('AutoTypeSpecifier','DecltypeAutoSpecifier','TypenameTypeParameter','CompoundRequirement')}
        prefix = 'template<class __X> requires '
        parsed_lines = None
        for kind,anchor,a,b in constraints:
            owner = targets.get((kind,anchor))
            if owner is None and kind in ('AutoTypeSpecifier','DecltypeAutoSpecifier') and '#' in text:
                # The lexical pass sees inactive #if branches. Without a
                # parsed declaration on that line, don't invent a syntax
                # diagnostic. Preserve all underlying parser diagnostics.
                if parsed_lines is None:
                    parsed_lines = {n.line for n in tree.root.walk()}
                if tree.location(anchor)['line'] not in parsed_lines:
                    flags['unattached_placeholder'] += 1
                    continue
            part = parser._parse_raw(prefix+text[a:b]+' void __f();',path)
            expr = next((n for n in part.root.walk('IdExpression')
                         if n.start==len(prefix) and n.text==text[a:b]),None)
            if not owner or not expr or part.diagnostics:
                fail(a,'unresolved type constraint')
                continue
            # Retain the qualified name and arguments as children so the
            # binder can resolve the constraint in its enclosing scope.
            expr.kind = 'TypeConstraint'
            target = expr.by_role('unqualifiedId')
            if target and target[0].name:
                expr.attrs['identifierLoc'] = target[0].name
            graft(expr,owner,a-len(prefix),'typeConstraint',replace=False)
            if kind in ('AutoTypeSpecifier','DecltypeAutoSpecifier'):
                ancestor = owner
                while ancestor and ancestor.start>a:
                    ancestor.start = a
                    ancestor = ancestor.parent
            flags['type_constraint'] += 1

    if extensions:
        # Preserve MSVC annotations as opaque syntax. Never infer a calling
        # convention or accept a missing host declaration from these tokens.
        decls = [n for n in tree.root.walk() if n.kind in ('FunctionDefinition','SimpleDeclaration','AliasDeclaration')]
        spaces = re.compile(r'\s*')
        inactive = None
        def inactive_extensions():
            # Lexing sees both sides of #if. Ask the same preprocessor which
            # masked specifiers survive, without changing the AST or offsets.
            if '#' not in text:return set()
            prefix = '__kwon_declspec_'
            code = ''.join(segments)
            while prefix in code or prefix in text:prefix += '_'
            spans = {(x,y) for x,y,_ in extensions}
            markers = {a:prefix+str(a)+'_' for a,b in spans}
            chunks = []
            pos = 0
            for start,end,x,y in edits:
                if (x,y) not in spans:continue
                chunks.extend((code[pos:start],' '+markers[x]+' '))
                pos=end
            chunks.extend((code[pos:],'\n'+prefix+'end\n'))
            marked = parser._exchange('',path,op='expand',marked=''.join(chunks))['marked']
            if prefix+'end' not in marked:return set()
            return {x for _,_,x,y in edits if (x,y) in spans and markers[x] not in marked}

        for a,b,kind in reversed(extensions):
            # Slicing from each specifier to every later declaration copies
            # gigabytes of text in generated sources. Check trivia once.
            next_token = spaces.match(text,b).end()
            owners = [n for n in decls if n.start<=a<b<=n.end or
                      b<=n.start<=next_token]
            if not owners:
                if inactive is None:inactive=inactive_extensions()
                if a in inactive:
                    flags['inactive_msvc_specifier'] += 1
                    continue
                fail(a,'unattached MSVC specifier')
                continue
            owner = min(owners,key=lambda n:n.end-n.start)
            spec = type(owner)(tree,kind,'msvcSpecifier',a,b,{})
            if vendor and text[a:b] in vendor:
                _,value,file,line,_ = vendor[text[a:b]]
                spec.attrs.update(expandedText=value,macroFile=file,macroLine=line)
                flags['vendor_macro'] += 1
            spec.parent = owner
            owner.start = min(a,owner.start)
            owner.children.append(spec)
            owner.children.sort(key=lambda n:n.start)
            flags['msvc_specifier'] += 1

    if front_attributes:
        lambdas = {n.start:n for n in tree.root.walk('LambdaExpression')}
        for start,a,b in front_attributes:
            attr = parser._parse_raw(text[a:b]+' int __ast_attr;',path)
            nodes = [n for n in attr.root.walk('CxxAttribute') if n.start==0]
            if start not in lambdas or attr.diagnostics or len(nodes)!=1:
                fail(a,'unresolved lambda front attribute')
                continue
            graft(nodes[0],lambdas[start],a,'frontAttributeList',replace=False)
            flags['lambda_front_attribute'] += 1

    if aliases or assumes or bindings:
        semis = {n.start:n for n in tree.root.walk('EmptyDeclaration') if n.text==';'}
        for a,b,binding,offset in bindings:
            if b not in semis:  # inactive preprocessor branch
                continue
            semi = semis[b]
            parent = semi.parent
            parent.children.remove(semi)
            graft(binding,parent,offset,semi.role,replace=False)
            flags['file_structured_binding'] += 1
        for start,end in aliases:
            if end not in semis:
                fail(start,'unresolved alias initializer')
                continue
            decl = parser.parse(text[start:end+1],path)
            children = decl.root.children
            if decl.diagnostics or len(children)!=1 or children[0].kind!='AliasDeclaration':
                fail(start,'invalid alias initializer')
                continue
            owner = semis[end].parent
            owner.start = start
            graft(children[0],owner,start,'declaration')
        for start,a,b,end in assumes:
            if end not in semis:
                continue
            prefix = 'auto __ast_condition(){return '
            part = parser.parse(prefix+text[a:b]+';}',path)
            values = list(part.root.walk('ReturnStatement'))
            if part.diagnostics or len(values)!=1 or not values[0].by_role('expression'):
                fail(a,'invalid assume expression')
                continue
            owner = semis[end].parent
            owner.start,owner.kind = start,'AssumeStatement'
            graft(values[0].one('expression'),owner,a-len(prefix),'expression')
            flags['assume'] += 1
    if 'template' in words and '...' in text:
        template_packs(tree,tokens,words,flags)
    nested_declarators(parser,tree,flags)
    if fragment:
        outer = next(tree.root.walk('BracedInitList'),None)
        if outer:
            outer.role,outer.parent = 'initializer',tree.root
            outer.start,outer.end = 0,len(text)
            tree.root.children = [outer]
            flags['initializer_fragment'] += 1
        else:
            fail(0,'expected initializer list')
    tree.headers = headers
    tree.external_headers = external
    tree.include_watch = include_watch
    tree.annotation_starts = annotations
    tree.reflection = reflection
    tree.adaptations = dict(flags)
    return tree
