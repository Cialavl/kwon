"""C++23 source tokens with physical offsets for the grammar view."""
from dataclasses import dataclass
import re


ALTERNATIVE = dict(zip(
    '<: :> <% %> %: %:%: and and_eq bitand bitor compl not not_eq or or_eq xor xor_eq'.split(),
    '[ ] { } # ## && &= & | ~ ! != || |= ^ ^='.split()))
KEYWORDS = frozenset("""
alignas alignof asm auto bool break case catch char char8_t char16_t char32_t
class concept const consteval constexpr constinit const_cast continue co_await
co_return co_yield decltype default delete do double dynamic_cast else enum
explicit export extern false float for friend goto if inline int long mutable
namespace new noexcept nullptr operator private protected public register
reinterpret_cast requires return short signed sizeof static static_assert
static_cast struct switch template this thread_local throw true try typedef
typeid typename union unsigned using virtual void volatile wchar_t while
""".split())
UCN = r'\\(?:u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|u\{[0-9a-fA-F]+\}|N\{[^}\n]+\})'
IDENT = rf'(?:[^\W\d]|{UCN})(?:\w|[\u0300-\u036f]|{UCN})*'
LEXEME = re.compile(
    r'(?P<space>[ \t\v\f]+)|(?P<newline>\r?\n)|'
    r'(?P<comment>//[^\n]*|/\*[\s\S]*?\*/)|'
    r'(?P<quoted>(?:u8|u|U|L)?(?:R"(?P<tag>[^ ()\\\t\r\n\v\f]{0,16})\([\s\S]*?\)(?P=tag)"|'
    r'"(?:\\.|[^"\\\r\n])*"|\x27(?:\\.|[^\x27\\\r\n])*\x27)(?:'+IDENT+r')?)|'
    r'(?P<number>(?:[0-9]|\.[0-9])(?:[EePp][+-]|\x27\w|\w|\.|'+UCN+r')*)|'
    r'(?P<name>'+IDENT+r')|'
    r'(?P<punct>%:%:|<=>|>>=|<<=|->\*|\.\.\.|<(?=::(?![:>]))|::|->|\.\*|'
    r'<<|>>|<=|>=|==|!=|\+\+|--|&&|\|\||[*/%+\-&^|]=|<:|:>|<%|%>|%:|##|.)')
SPLICE = re.compile(r'\\[ \t\v\f]*\r?\n')
HEADER = re.compile(r'<[^>\r\n]+>|"[^"\r\n]+"')
RAW = re.compile(r'(?:u8|u|U|L)?R"([^ ()\\\t\r\n\v\f]{0,16})\([\s\S]*?\)\1"')
DIRECTIVES = frozenset('if ifdef ifndef elif elifdef elifndef endif else define undef include line pragma error warning'.split())


@dataclass(frozen=True,slots=True)
class Token:
    value: str
    start: int
    end: int
    category: str


def tokenize(text,pp=False,header_names=True):
    # Physical offsets survive escaped newlines. Keep the original spelling
    # in the enclosing Tree even when a token has an alternative spelling.
    offsets = None
    if '\\' in text and SPLICE.search(text):
        offsets = []
        start = 0
        for m in SPLICE.finditer(text):
            offsets.extend(range(start,m.start()))
            start = m.end()
        offsets.extend(range(start,len(text)))
        source = ''.join(text[i] for i in offsets)
    else:
        source = text
    def token(value,a,b,kind):
        if offsets:
            a,b = offsets[a],offsets[b-1]+1
        return Token(value,a,b,kind)
    tokens = []
    i = 0
    while i<len(source):
        if source.startswith('/*',i) and source.find('*/',i+2)<0:
            raise ValueError('unterminated comment at '+str(i))
        if header_names and source[i] in '<"' and tokens and (tokens[-1].value in ('include','import') or
                (len(tokens)>1 and tokens[-2].value=='__has_include' and tokens[-1].value=='(')):
            h = HEADER.match(source,i)
            if h:
                tokens.append(token(h[0],i,h.end(),'header'))
                i = h.end()
                continue
        m = LEXEME.match(source,i)
        if not m:
            raise ValueError('invalid source character at '+str(i))
        a,i = i,m.end()
        kind,value = m.lastgroup,m[0]
        if kind in ('space','comment'):
            continue
        if kind=='newline':
            if pp:
                tokens.append(token('\n',a,i,kind))
            continue
        if value=='>>':
            # A shift consumes both halves. Template closers consume one each.
            tokens.append(token('>',a,a+1,'shift'))
            tokens.append(token('>',a+1,i,'punct'))
            continue
        if value in ALTERNATIVE:
            value,kind = ALTERNATIVE[value],'punct'
        tokens.append(token(value,a,i,kind))
    return tokens


STRING = re.compile(r'(u8|u|U|L)?R?"')


def string_parts(values):
    """C++23 adjacent literals must agree on non-empty encodings and suffixes."""
    prefixes = {STRING.match(s)[1] for s in values}-{None}
    suffixes = {s[s.rindex('"')+1:] for s in values}-{''}
    if len(prefixes)>1 or len(suffixes)>1:
        raise ValueError('incompatible string literal prefixes or suffixes')
    return next(iter(prefixes),''),next(iter(suffixes),'')


def char_match(predicate,text,i):
    """Length consumed by prose terminals in Annex A.3."""
    c = text[i]
    if predicate=='$keyword':
        return len(text) if i==0 and text in KEYWORDS else 0
    if predicate=='$identifier-start':
        return int(c.isidentifier())
    if predicate=='$identifier-continue':
        return int(('a'+c).isidentifier())
    if predicate=='$preprocessing-token':
        return int(not c.isspace())
    if predicate=='$r-char':
        return 1
    if predicate=='$d-char':
        return int('!'<=c<='~' and c not in '()\\')
    if predicate=='$conditional-escape-sequence-char':
        return int(' '<=c<='~' and c not in '01234567\'"?\\abfnrtvNouUx')
    excluded = {'$n-char':'}','$q-char':'"','$h-char':'>',
                '$basic-c-char':"'\\",'$basic-s-char':'"\\'}
    return int(predicate in excluded and c not in '\n\r'+excluded[predicate])


def special_match(predicate,tokens,i):
    token = tokens[i]
    if predicate=='$balanced-token':
        return token.value not in ('(',')','[',']','{','}','\n')
    if predicate=='$lparen':
        return token.value=='(' and (not i or tokens[i-1].end==token.start)
    if predicate=='$new-line':
        return token.value=='\n'
    if predicate=='$h-preprocessing-token':
        return token.value not in ('>','\n')
    return False
