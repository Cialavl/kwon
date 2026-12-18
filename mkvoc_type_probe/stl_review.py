"""Verify raw Clang overloads against written arguments, without editor predictions.

Raw targets remain in reference/. Emit a second, auditable view retaining
unresolved overloads and recording every change with its justification.
"""
from collections import Counter,defaultdict
from functools import lru_cache
import json
from pathlib import Path
import re

from cpp_index_events import visit
from build_std_instances import common,witness
from stl_reference import (OUT,REF,SPECIAL,batch,profile,source,kind,runtime,sdk,rows,
                           word_at,targets,save)


def single_call(path,line,col,name):
    # Accept only a complete, simple written identifier argument. A nested
    # call, braced list, or pack inside the parentheses needs more context.
    data = rows(path)[line].decode('utf8','replace')
    start = len(data.encode('utf-16-le')[:col*2].decode('utf-16-le'))+len(name)
    tail = data[start:]
    match = re.match(r'\s*(<[^();<>]+>)?\s*\(\s*(\w+)\s*\)',tail)
    if match:
        return bool(match[1]),match[2],len(data[:start+match.start(2)].encode())+1


@lru_cache(maxsize=8192)
def signature(path,line,col,name):
    # Independent of the editor cursor/parameter list. Require complete
    # source signatures and never discard a defaulted or variadic parameter.
    data = b'\n'.join(rows(path)[line:line+6]).decode('utf8','replace')
    tail = data.encode('utf-16-le')[col*2:].decode('utf-16-le')
    match = re.match(re.escape(name)+r'\s*\(([^(){};]*)\)',tail)
    if not match or '=' in match[1] or '...' in match[1] or '/*' in match[1]:
        return None
    depth,params = 0,['']
    for ch in match[1]:
        if ch=='<':
            depth += 1
        if ch=='>':
            depth -= 1
        if depth<0:
            return None
        if ch==',' and depth==0:
            params.append('')
        else:
            params[-1] += ch
    if depth:
        return None
    return [p.strip() for p in params if p.strip()]


@lru_cache(maxsize=1)
def objects(tu,origin):
    return {(tok.location.line,tok.location.column):cur.referenced.spelling
            for tok,cur in batch(tu,origin)
            if kind(cur) in ('DECL_REF_EXPR','MEMBER_REF_EXPR') and cur.referenced
            and kind(cur.referenced) in ('VAR_DECL','PARM_DECL','FIELD_DECL')}


def selected(tu,origin,line,col,name,files,raw):
    case = single_call(origin,line,col,name)
    if not case:
        return
    candidates = []
    for dest in raw:
        i,l,c = dest
        args = signature(files[i],l,c,name)
        if args is None:
            return
        if len(args)==1:
            candidates.append((dest,args[0]))
    if len(candidates)==1:
        return candidates[0][0],'only unary signature without defaults or packs'
    if len(candidates)!=2 or not case[0]:
        return
    # For the explicit template-id, the non-deduced referred type must
    # match on both overloads and the argument must name an actual object.
    refs = {}
    for dest,arg in candidates:
        match = re.fullmatch(r'([^&]+<[^&]+>)\s*(&&?)\s*\w*',arg)
        if not match:
            return
        refs[match[2]] = (dest,match[1])
    if set(refs)!={'&','&&'} or refs['&'][1]!=refs['&&'][1]:
        return
    _,ci,_ = runtime()
    pos = ci.SourceLocation.from_position(tu,tu.get_file(str(origin)),line+1,case[2])
    obj = ci.Cursor.from_location(tu,pos)
    if (obj and obj.referenced and obj.referenced.spelling==case[1] and
            kind(obj.referenced) in ('VAR_DECL','PARM_DECL','FIELD_DECL')):
        return refs['&'][0],'named object is an lvalue, matching non-deduced & versus &&'
    # A point inside a constructor initializer may designate the outer
    # class or statement. Require a direct entity reference on the token.
    if objects(tu,origin).get((line+1,case[2]))==case[1]:
        return refs['&'][0],'argument token directly references a named object (& versus &&)'


def extra(tu,manifest):
    found = defaultdict(lambda:defaultdict(set))
    origins = {}
    for f in manifest['files']:
        data = json.loads((REF/f['name']).read_bytes())
        origins[Path(f['path'])] = {(l,c,w) for l,c,w,k in data['unresolved']}

    def add(loc,word,cur,group):
        path = sdk(str(loc.file))
        if path not in origins:
            return
        name,col = word_at(path,loc.line,loc.column)
        key = loc.line-1,col,word
        if name!=word or key not in origins[path]:
            return
        for point,_ in targets(cur,word):
            if point!=(path,key[0],col):
                found[path][(*key,group)].add(point)

    visit(tu,lambda loc,w,c:add(loc,w,c,'instantiation'))
    for c in tu.cursor.get_children():
        if kind(c)=='MACRO_INSTANTIATION' and c.referenced and c.location.file:
            add(c.location,c.spelling,c.referenced,'macro')
    return found


def namespace_targets(tu,manifest):
    """Check names qualified by object-like namespace macros via real using-declarations."""
    _,ci,_ = runtime()
    names = {}
    cases = {}
    for file in manifest['files']:
        origin = Path(file['path'])
        if origin.name in SPECIAL:
            continue
        doc = json.loads((REF/file['name']).read_bytes())
        for line,col,word,role in doc['unresolved']:
            if role in ('PREPROCESSING_DIRECTIVE','CXX_METHOD'):
                continue
            data = rows(origin)[line].decode('utf8','replace')
            prefix = data.encode('utf-16-le')[:col*2].decode('utf-16-le')
            name = re.search(r'\b([A-Z_][A-Z_0-9]*)\s+$',prefix)
            if not name:
                continue
            key = name[1],word
            cases[origin,line,col,word] = key
            names[key] = None
    qualifiers = {}
    for cur in tu.cursor.get_children():
        if kind(cur)!='MACRO_DEFINITION':
            continue
        pieces = list(cur.get_tokens())
        body = ''.join(t.spelling for t in pieces[1:])
        if re.fullmatch(r'::(?:\w+::)*',body):
            qualifiers[cur.spelling] = body
    probes = {}
    code = source()
    for macro,word in sorted(names):
        if macro not in qualifiers or not word.isidentifier():
            continue
        start = 'namespace check_lookup { using '+macro+' '
        probes[code.count('\n')+1] = (len(start)+1,macro,word)
        code += start+word+'; }\n'
    probe,_ = profile(code)
    main = probe.get_file(str(OUT/'all.cpp'))
    for line,(col,macro,word) in probes.items():
        obj = ci.Cursor.from_location(probe,ci.SourceLocation.from_position(probe,main,line,col))
        if obj and obj.referenced and obj.referenced.spelling==word:
            names[macro,word] = {p for p,_ in targets(obj.referenced,word)}
    return {key:names[value] for key,value in cases.items() if names[value]}


def main():
    manifest = json.loads((OUT/'manifest.json').read_bytes())
    tu,errors = profile(source())
    if errors:
        raise RuntimeError(errors[:3])
    additional = extra(tu,manifest)
    namespaces = namespace_targets(tu,manifest)
    _,ci,_ = runtime()
    # Hold out two element and character types. Reparse the headers from
    # source and never read the editor's persisted instance bindings.
    samples = common(witness('short','char16_t',fresh=source()),
                     witness('unsigned short','char32_t',fresh=source()))
    reasons = Counter()
    summary = Counter()
    unresolved = Counter()
    for file in manifest['files']:
        name = file['name']
        doc = json.loads((REF/name).read_bytes())
        origin = Path(doc['path'])
        files = list(map(Path,doc['paths']))
        changes = []
        for row in doc['rows']:
            line,col,word,g,raw = row
            if g=='overload' and len(raw)>1:
                result = selected(tu,origin,line,col,word,files,raw)
                if result:
                    choice,reason = result
                    changes.append([line,col,word,raw,choice,reason])
                    reasons[reason] += 1
                    row[4] = [choice]
        new = set()
        source_file = tu.get_file(str(origin)) if origin.name not in SPECIAL else None
        for line,col,word,role in doc['unresolved']:
            if role in ('CXX_METHOD','PREPROCESSING_DIRECTIVE'):
                continue
            data = rows(origin)[line]
            byte = len(data.decode('utf8','replace').encode('utf-16-le')[:col*2].decode('utf-16-le').encode())
            point = samples.get((origin,line+1,byte+1,word))
            if (line,col,word,'instantiation') in additional[origin] or (line,col,word,'macro') in additional[origin]:
                continue
            # A dependent member can have distinct targets under different
            # template arguments. Include the original TU as another witness.
            group = 'holdout' if point else 'point'
            if source_file:
                pos = ci.SourceLocation.from_position(tu,source_file,line+1,byte+1)
                cur = ci.Cursor.from_location(tu,pos)
                if cur and cur.kind.is_declaration() and cur.location!=pos:
                    # An enclosing declaration such as begin() is not the
                    # target of ranges::begin in the noexcept expression.
                    qualified = namespaces.get((origin,line,col,word))
                    if qualified and cur.spelling==word:
                        additional[origin][line,col,word,group].update(qualified)
                elif cur and cur.referenced and cur.referenced.spelling==word:
                    for candidate,_ in targets(cur.referenced,word):
                        if candidate!=(origin,line,col):
                            additional[origin][line,col,word,group].add(candidate)
            if point:
                dst,ln,ch = point
                written,character = word_at(dst,ln,ch)
                if written==word:
                    additional[origin][line,col,word,group].add((dst,ln-1,character))
        for (ln,c,w,g),points in additional[origin].items():
            expected = []
            for path,l,col in points:
                if path not in files:
                    files.append(path)
                expected.append([files.index(path),l,col])
            doc['rows'].append([ln,c,w,g,sorted(expected)])
            new.add((ln,c,w))
        doc['unresolved'] = [r for r in doc['unresolved'] if tuple(r[:3]) not in new]
        doc['paths'] = list(map(str,files))
        doc['decisions'] = changes
        doc['groups'] = Counter(r[3] for r in doc['rows'])
        summary.update(doc['groups'])
        unresolved.update(r[3] for r in doc['unresolved'])
        save(OUT/'reviewed'/name,doc)
    save(OUT/'review.json',dict(targets=summary,overloads=reasons,no_target=unresolved))
    print(summary,reasons,unresolved.total())


if __name__=='__main__':
    main()
