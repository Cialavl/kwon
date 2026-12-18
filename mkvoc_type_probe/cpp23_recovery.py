"""Declaration-level recovery for incomplete C++ buffers, separate from acceptance."""
from cpp23_chart import Budget,Branch,SyntaxFailure,recognize
from cpp23_grammar import grammar
from cpp23_tokens import tokenize


def boundaries(tokens):
    stack = []
    closing = {'(':')','[':']','{':'}'}
    for i,t in enumerate(tokens):
        word = t.value
        if word in closing:
            stack.append(closing[word])
        elif stack and word==stack[-1]:
            stack.pop()
        if not stack and (word==';' or (word=='}' and
                (i+1==len(tokens) or tokens[i+1].value not in (';',',','catch','else')))):
            yield i+1


def recover(text,limit):
    """Keep complete neighbours and mark failures with physical spans.
    Only enter after a failed strict parse. Never recover budget exhaustion.
    """
    tokens = tokenize(text)
    budget = Budget(limit)
    g = grammar()
    parts = []
    errors = []
    groups = list(boundaries(tokens))
    if not groups or groups[-1]!=len(tokens):
        groups.append(len(tokens))
    i = 0
    while i<len(groups):
        start = groups[i-1] if i else 0
        # A closing brace may terminate a lambda or braced initializer
        # inside a longer declaration. Try the following boundary as well.
        a = tokens[start].start
        failure = None
        for last in range(i,min(i+2,len(groups))):
            b = tokens[groups[last]-1].end
            try:
                branch = recognize(g,text,'translation-unit',budget,stream=tokens[start:groups[last]])
            except SyntaxFailure as exc:
                if failure is None:
                    failure = (a,b,exc)
                continue
            parts.extend(branch.children)
            i = last
            break
        else:
            a,b,exc = failure
            bad = tokens[start:groups[i]]
            parts.append(Branch('error-declaration',0,a,b,tuple(bad)))
            errors.append((a,b,str(exc)))
        i += 1
    if not errors:
        # A malformed TU may consist entirely of individually valid
        # declarations, e.g. two primary module declarations.
        errors.append((0,len(text),'invalid translation-unit declaration sequence'))
    return Branch('translation-unit',0,0,len(text),tuple(parts)),budget.count,errors
