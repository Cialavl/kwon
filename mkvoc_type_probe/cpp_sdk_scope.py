"""Recover SDK members whose source expression lost its cursor inside a macro."""
import re


ASSERTION = re.compile(r'^\s*(?:_STL_ASSERT|_STL_VERIFY|_STL_INTERNAL_CHECK)\(\s*!?\s*$')
ARGS = re.compile(r'\s*\(\s*((?:\w+\s*(?:,\s*\w+\s*)*)?)\)')
INIT = re.compile(r'(?:(?:^|[:,])\s*(\w+)|\b(return)(?:\s+(\w+))?)\s*\{([^{}]*)\.\s*$',re.S)


def one(values):
    items = list(values)
    return items[0] if len(items)==1 else None


def aggregate(fn,owner,lines,line,col,word):
    # A dependent initializer may only expose an UNEXPOSED_EXPR cursor.
    # Use the *declared* result or the specific field being constructed.
    left = '\n'.join([*lines[max(0,line-5):line-1],lines[line-1][:col]])
    m = INIT.search(left)
    if not m or m[4].strip() and not m[4].rstrip().endswith(','):
        return
    if m[2]:
        record = fn.result_type.get_declaration()
        if m[3] and (not record or m[3]!=record.spelling):
            return
    elif owner and (fn.kind.name=='CONSTRUCTOR' or
                    fn.kind.name=='FUNCTION_TEMPLATE' and fn.spelling.partition('<')[0]==owner.spelling):
        target = one(c for c in owner.get_children() if c.kind.name=='FIELD_DECL' and c.spelling==m[1])
        if not target:
            return
        record = target.type.get_declaration()
    else:
        return
    if record and record.kind.name in ('STRUCT_DECL','CLASS_DECL','CLASS_TEMPLATE'):
        return one(c for c in record.get_children() if c.kind.name=='FIELD_DECL' and c.spelling==word)


def member(cur,lines,line,col,word):
    if not cur:
        return
    row = lines[line-1]
    before,after = row[:col],row[col+len(word):]
    field = before.rstrip().endswith('.') and re.match(r'\s*=(?!=)',after)
    args = ARGS.match(after) if ASSERTION.match(before) else None
    if not (field or args):
        return
    fn = cur.semantic_parent
    if not fn or fn.kind.name not in ('CXX_METHOD','FUNCTION_TEMPLATE','FUNCTION_DECL','CONSTRUCTOR'):
        return
    owner = fn.semantic_parent
    if field:
        return aggregate(fn,owner,lines,line,col,word)
    if not owner or owner.kind.name not in ('CLASS_DECL','STRUCT_DECL','CLASS_TEMPLATE'):
        return
    count = len(args[1].split(',')) if args[1] else 0
    choices = []
    for method in owner.get_children():
        if method.spelling!=word:
            continue
        if method.kind.name!='CXX_METHOD' or method.type.is_function_variadic():
            return
        params = list(method.get_arguments())
        if any(any(t.spelling in ('=','...') for t in param.get_tokens()) for param in params):
            return
        if len(params)==count:
            choices.append(method)
    return one(choices)
