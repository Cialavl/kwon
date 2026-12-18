"""Navigation for macro-generated declarations and uninstantiated lambdas."""
from pathlib import Path
import re
from cpp_environment import macro_lines
from cpp_saved_links import location
from cpp_symbols import child,position
from cpp23_tokens import LEXEME


def key(u,start,word):
    pos = position(u.tree,start)
    return pos['line'],pos['character'],word


def invocation(text,start,word):
    # One spelling per argument. Complex expressions have independent
    # references, not a single identifier to concatenate or declare.
    left = text.rfind('\n',0,start)+1
    right = text.find('\n',start)
    tokens = [t for t in LEXEME.finditer(text,left,len(text) if right<0 else right)
              if t.lastgroup not in ('space','comment')]
    i = next((i for i,t in enumerate(tokens) if t.start()==start and t[0]==word),None)
    if i is None or i<2 or i+1>=len(tokens) or tokens[i+1][0] not in (',',')'):
        return
    pos = i-1
    while pos>=2 and tokens[pos][0]==',' and tokens[pos-1].lastgroup=='name':
        pos -= 2
    if pos>=1 and tokens[pos][0]=='(' and tokens[pos-1].lastgroup=='name':
        return tokens[pos-1],(i-1-pos)//2


def generated_call(links,body,param,word):
    # Follow only a pasted *callee*. A pasted variable on the left of "="
    # would lead straight back to the invocation itself.
    pattern = r'\b(\w+)\s*##\s*'+re.escape(param)+r'\s*\('
    names = {prefix+word for prefix in re.findall(pattern,body)}
    if len(names)!=1:
        return []
    name = names.pop()
    signature = re.compile(r'^\s*[\w:&* \t]+\b('+re.escape(name)+r')\s*\([^;{}]*\)\s*;\s*$')
    targets = []
    for path in {t[0] for group in links.values() for t in group}:
        if path.suffix.lower() not in ('.h','.hpp','.hxx'):
            continue
        try:
            for row,line in enumerate(macro_lines(path,path.stat().st_mtime_ns)):
                if name not in line:
                    continue
                match = signature.fullmatch(line)
                if match:
                    col = len(line[:match.start(1)].encode('utf-16-le'))//2
                    targets.append(dict(location(path,row,col,name),expansion=name,origin='token-paste'))
        except (OSError,UnicodeError):
            continue
    return targets if len(targets)==1 else []


def macro_argument(project,u,start,word):
    if not word or not word.isidentifier():
        return []
    call = invocation(u.tree.text,start,word)
    if not call:
        return []
    token,number = call
    links = project.saved.table(project,u)
    hits = links.get(key(u,token.start(),token[0]),())
    if len(hits)!=1 or hits[0][3]:
        return []
    path,row,col,_ = hits[0]
    try:
        lines = macro_lines(path,path.stat().st_mtime_ns)
        line = lines[row]
        head = re.match(r'\s*#\s*define\s+(\w+)\(([^)]*)\)',line)
        if not head or head[1]!=token[0] or head.start(1)!=col:
            return []
        args = list(re.finditer(r'\w+|\.\.\.',head[2]))
        if number>=len(args) or args[number][0]=='...':
            return []
        slot = args[number]
        body = line[head.end():]
        i = row
        while body.endswith('\\') and i-row<128:
            i += 1
            body = body[:-1]+lines[i]
    except (OSError,UnicodeError,IndexError):
        return []
    if '##' in body:
        pasted = generated_call(links,body,slot[0],word)
        if pasted:
            return pasted
    # Only mark a generated declaration if another bound use actually
    # resolves to this spelling. An unknown argument must remain unknown.
    line,char,_ = key(u,start,word)
    if any(w==word and (r,c)!=(line,char) and (Path(u.path),line,char,None) in targets
           for (r,c,w),targets in links.items()) and re.search(r'\b'+re.escape(slot[0])+r'\b',body):
        hit = location(path,row,head.start(2)+slot.start(),slot[0])
        return [dict(hit,expansion=slot[0],origin='macro-parameter')]
    return []


def dependent_candidates(project,u,start,word):
    # An unused generic lambda has no concrete member declaration. Offer
    # observed alternatives only for identical, captureless bodies in this
    # translation unit. Never supply these to type inference or references.
    if not project.saved or not u.tree.text[max(0,start-12):start].rstrip().endswith(('.','->')):
        return []
    links = project.saved.table(project,u)
    if not links or key(u,start,word) in links:
        return []
    nodes = list(u.node_at(start))
    lam = next((n for n in nodes if n.kind=='LambdaExpression'),None)
    member = next((n for n in nodes if n.kind=='MemberExpression'),None)
    if not lam or not member or not lam.text.startswith('[]'):
        return []
    receiver = child(member,'baseExpression')
    if not receiver or not receiver.text.isidentifier():
        return []
    declarator = child(lam,'lambdaDeclarator')
    if not declarator or not any(
            any(spec.kind=='AutoTypeSpecifier' for spec in p.by_role('typeSpecifierList'))
            and any(n.name==receiver.text for n in p.walk('NameId'))
            for p in declarator.walk('ParameterDeclaration')):
        return []
    # Require a complete, matching member set on each observed body.
    fields = [(field.start-lam.start,field.text) for m in lam.walk('MemberExpression')
              if (base:=child(m,'baseExpression')) and base.text==receiver.text
              and (field:=child(m,'memberId'))]
    targets = set()
    for other in u.binding_tree.root.walk('LambdaExpression'):
        if other is lam or other.text!=lam.text:
            continue
        if not all(key(u,other.start+delta,name) in links for delta,name in fields):
            continue
        targets.update(links.get(key(u,other.start+start-lam.start,word),()))
    # VS Code opens a single hit immediately. Never let a speculative
    # alternative appear as a unique binding.
    if len(targets)<2 or any(t[3] for t in targets):
        return []
    return [dict(location(p,row,col,word),origin='dependent-candidate')
            for p,row,col,_ in sorted(targets)]
