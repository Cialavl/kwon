"""Preserve C++ source spellings across token and preprocessing changes."""
from pathlib import Path
import re
from cpp23_tokens import ALTERNATIVE,LEXEME,STRING,KEYWORDS,string_parts
from cpp_environment import find_header


DIGRAPH = re.compile(r'<[:%]|[:%]>|%:')
VA_HEADER = re.compile(r'(?m)^\s*#\s*include\s*<(?:cstdarg|stdarg\.h)>')
VA_OVERRIDE = re.compile(r'(?m)^\s*#\s*(?:define|undef)\s+va_arg\b')
HAS_INCLUDE = re.compile(r'__has_include\s*\(\s*([<"])([^>"\n]+)[>"]\s*\)')
LINE = re.compile(r'#[ \t]*line[ \t]+([1-9][0-9]*)(?:[ \t]+("[^"\n]*"|\w+))?[ \t]*(?://[^\n]*)?(?=\r?\n|\Z)')


def digraphs(text):
    if DIGRAPH.search(text):
        # Tokenize longest punctuation first, including the <:: exception.
        for m in LEXEME.finditer(text):
            if m[0] in ALTERNATIVE and not m[0][0].isalpha():
                yield m.start(),m.end(),ALTERNATIVE[m[0]]


def header_test(file,text,offset,profile):
    match = HAS_INCLUDE.match(text,offset)
    if not match:
        return None
    relative = Path(match[2])
    path,_=find_header(file,relative,match[1]=='"',profile)
    return match.start(),match.end(),'1' if path else '0'


def literal_runs(text,tokens):
    """Only group source literals separated by whitespace or comments.
    Do not join the end of a directive with the next logical source line.
    """
    run = []
    for token in tokens:
        if not STRING.match(token[0]):
            if len(run)>1:
                yield run
            run = []
            continue
        if run and '\n' in text[run[-1].end():token.start()]:
            line = text[text.rfind('\n',0,run[0].start())+1:run[0].start()]
            if line.lstrip().startswith(('#','%:')):
                if len(run)>1:
                    yield run
                run = []
        run.append(token)
    if len(run)>1:
        yield run


def variadic_argument(words,i):
    """Find the top-level macro comma. Parenthesized expressions may contain commas."""
    if words[i+1:i+2]!=['(']:
        return None
    depth = 0
    comma = None
    for j in range(i+2,len(words)):
        w = words[j]
        if w==')' and depth==0:
            if comma is not None and comma>i+2 and j>comma+1:
                return comma+1,j
            break
        if w==',' and depth==0:
            if comma is not None:
                break
            comma = j
        if w==';' and depth==0:
            break
        depth += (w=='(')-(w==')')
    return None


def attribute_keywords(words):
    """Keywords in an attribute-token are identifiers, but arguments are opaque."""
    i = 0
    while i+1<len(words):
        if words[i]!='[' or words[i+1]!='[':
            i += 1
            continue
        i += 2
        if words[i:i+1]==['using'] and words[i+2:i+3]==[':']:
            i += 3
        depth = 0
        while i<len(words):
            w = words[i]
            if not depth and w in (']',';'):
                break
            if not depth and w in KEYWORDS:
                yield i
            depth += (w=='(')-(w==')')
            i += 1


class Phases:
    def __init__(self,text,path,profile,tokens,words,changes,flags,identifiers):
        self.strings = {}
        self.va = {}
        self.lines = {}
        self.braced = set()
        attrs = set(attribute_keywords(words)) if '[' in words else set()
        va = 'va_arg' in words and VA_HEADER.search(text) and not VA_OVERRIDE.search(text)
        if '"' in text:
            for run in literal_runs(text,tokens):
                try:
                    prefix,suffix = string_parts([t[0] for t in run])
                except ValueError:
                    # Keep the original tokens for frontend diagnostics.
                    continue
                a,b = run[0].start(),run[-1].end()
                # The frontend combines some literals but truncates their span
                # to the first token. Represent one token, keep every physical
                # spelling below. Never reinterpret hex escapes across a seam.
                self.strings[a] = (b,prefix,suffix,run)
                changes.append((a,b,prefix+'""'+suffix))
        for i,(w,token) in enumerate(zip(words,tokens)):
            if w=='__has_include' and profile:
                test = header_test(Path(path),text,token.start(),profile)
                if test:
                    changes.append(test)
                    flags['has_include'] += 1
            if w=='#' and words[i+1:i+2]==['line']:
                match = LINE.match(text,token.start())
                if match and len(match[1])<=10 and int(match[1])<=2147483647:
                    self.lines[tokens[i+1].start()] = match
            if w=='va_arg' and va:
                bounds = variadic_argument(words,i)
                if bounds:
                    first,last = bounds
                    a,b = tokens[first].start(),tokens[last].start()
                    # sizeof(type-id) lets the frontend parse both operands.
                    # Zero-width inserts leave all user offsets intact.
                    changes.extend(((a,a,'sizeof('),(b,b,')')))
                    self.va[token.start()] = (a,tokens[last-1].end())
            if w=='{' and i>=2 and words[i-1]=='<' and words[i-2].isidentifier():
                # The MSVC dialect also accepts a braced non-type argument.
                # Let the worker parse the braced-init-list, then discard
                # the synthetic type before symbol collection.
                self.braced.add(token.start())
                changes.append((token.start(),token.start(),'__kwon_list_arg'))
            if i in attrs:
                code = '__kwon_attribute_'+w
                while code in text:
                    code += '_'
                identifiers[code] = w
                changes.append((*token.span(),code))
                flags['scoped_attribute'] += 1

    def attach(self,tree,flags,fail):
        if self.lines:
            diagnostics = []
            for diag in tree.diagnostics:
                match = self.lines.get(tree.offset(*diag['span'][:2]))
                if diag['message']!='skipped #line directive' or not match:
                    diagnostics.append(diag)
                    continue
                attrs = dict(logicalLine=int(match[1]),fileToken=match[2])
                directive = type(tree.root)(tree,'LineDirective','preprocessing',*match.span(),attrs)
                directive.parent = tree.root
                tree.root.children.append(directive)
                flags['line_directive'] += 1
            tree.diagnostics = diagnostics
            tree.root.children.sort(key=lambda n:n.start)
        if not self.strings and not self.va and not self.braced:
            return
        for node in list(tree.root.walk()):
            if node.start in self.braced and node.kind=='BracedTypeConstruction':
                parent = node.parent
                if parent.kind=='ExpressionTemplateArgument' and node.by_role('bracedInitList'):
                    value = node.one('bracedInitList')
                    parent.children = [value]
                    value.parent,value.role = parent,'expression'
                    flags['braced_template_argument'] += 1
                else:
                    fail(node.start,'expected a braced template argument')
            if node.start in self.strings and node.kind in (
                    'StringLiteralExpression','UserDefinedStringLiteralExpression'):
                b,prefix,suffix,run = self.strings[node.start]
                node.attrs.update(encoding=prefix,suffix=suffix)
                node.end = b
                for token in run:
                    leaf = type(node)(tree,'StringLiteralToken','literalPart',*token.span(),{})
                    leaf.parent = node
                    node.children.append(leaf)
                flags['concatenated_string'] += 1
            if node.start not in self.va or node.kind!='CallExpression':
                continue
            args = node.by_role('expressionList')
            if len(args)!=2 or args[1].kind!='SizeofTypeExpression' or not args[1].by_role('typeId'):
                fail(node.start,'expected va_arg(expression, type-id)')
                continue
            first,second = args[0],args[1].one('typeId')
            if (second.start,second.end)!=self.va[node.start]:
                fail(node.start,'incomplete va_arg type-id')
                continue
            node.kind = 'VaArgExpression'
            first.role = 'expression'
            second.parent = node
            node.children = [first,second]
            flags['va_arg'] += 1
