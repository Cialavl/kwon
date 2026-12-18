"""Load the fixed C++23 grammar summary, preserving nonterminals and alternatives."""
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from html import unescape
from pathlib import Path
import re


URL = 'https://timsong-cpp.github.io/cppwp/n4950/gram'
SOURCE = Path('C:/Cpp_Libs/src/cppreference-20250209/n4950-gram.html')
DIGEST = 'aa88de2e795c08c008a28a79bc117e19d2539c5890c8124e57fbd0ca3db2a2f1'
BLOCK = re.compile(r"<h2 .*?href='#(\w+)'.*?</h2>|<div class='bnf'[^>]*>(.*?)</div>",re.S)
PROSE = ('any ', 'each ', 'an element ', 'a ( character ', 'the new-line ')
WORD = {'module-keyword':'module','import-keyword':'import','export-keyword':'export'}


@dataclass(frozen=True)
class Rule:
    name: str
    number: int
    # An atom is (spelling, is nonterminal, is optional). Special lexical
    # predicates start with '$' and consume exactly one input element.
    atoms: tuple


def blocks(raw):
    section = None
    for match in BLOCK.finditer(raw):
        if match[1]:
            section = match[1]
            continue
        text = unescape(re.sub('<[^>]+>','',match[2].replace('<br/>','\n'))).strip()
        text = re.sub(r'\n\u2003+', ' ',text)
        name,body = text.split(':',1)
        rows = [s.strip() for s in body.splitlines() if s.strip()]
        if rows[0]=='one of':
            if name=='n-char':
                rows = rows[1:]
            else:
                rows = ' '.join(rows[1:]).replace('\u2009','').split()
        yield section,name,rows


def atoms(name,line,names):
    if line.startswith(PROSE):
        yield '$'+name,False,False
        return
    if name=='operator':
        line = {'new[]':'new [ ]','delete[]':'delete [ ]','()':'( )','[]':'[ ]'}.get(line,line)
    for i,word in enumerate(line.split()):
        optional = word.endswith('opt')
        word = word.removesuffix('opt')
        # The first operator in operator-function-id is the actual keyword.
        nt = word in names and not (word=='operator' and i==0)
        yield WORD.get(word,word),nt,optional


class Grammar:
    def __init__(self,source):
        data = source.read_bytes()
        if sha256(data).hexdigest()!=DIGEST:
            raise ValueError(f'Unexpected N4950 source, see {URL}')
        rows = list(blocks(data.decode('utf8')))
        self.sections = {name:section for section,name,_ in rows}
        rules = defaultdict(list)
        for section,name,lines in rows:
            for line in lines:
                rhs = tuple(atoms(name,line,self.sections))
                if any(r.atoms==rhs for r in rules[name]):
                    continue
                rules[name].append(Rule(name,len(rules[name])+1,rhs))
        if len(rows)!=357 or len(rules)!=351:
            raise ValueError('Incomplete grammar snapshot')
        self.rules = dict(rules)
        self.lexical = {k for k,v in self.sections.items() if v=='lex'}
        self.preprocessor = {k for k,v in self.sections.items() if v=='cpp'}


@lru_cache(maxsize=1)
def grammar():
    return Grammar(SOURCE)
