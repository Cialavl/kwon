"""C++ source AST for editor buffers. Syntax only. No compiler, IFC or build required."""
from __future__ import annotations
import argparse
from bisect import bisect_right
from collections import Counter
import json
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import subprocess
import sys
from threading import Lock, Thread
from cpp23_syntax import adapted


WORKER = Path(__file__).with_name('ast_frontend')/'worker.cjs'


class ParseError(Exception):
    pass


class Node:
    __slots__ = ('tree','kind','role','start','end','attrs','children','parent')

    def __init__(self,tree,kind,role,start,end,attrs):
        self.tree,self.kind,self.role = tree,kind,role
        self.start,self.end,self.attrs = start,end,attrs
        self.children = []
        self.parent = None

    @property
    def text(self):
        return self.tree.text[self.start:self.end]

    @property
    def expanded(self):
        return self.attrs.get('expandedText',self.text)

    @property
    def line(self):
        return bisect_right(self.tree.starts,self.start)

    @property
    def name(self):
        if self.kind=='FunctionDefinition':
            d = self.one('declarator').one('coreDeclarator')
            return d.one('declaratorId').expanded if d.kind=='IdDeclarator' else d.expanded
        return self.attrs.get('identifierLoc')

    def by_role(self,role):
        return [n for n in self.children if n.role==role]

    def one(self,role):
        matches = self.by_role(role)
        if len(matches)!=1:
            raise ParseError(f'{self.kind} at line {self.line} has {len(matches)} {role} children')
        return matches[0]

    def walk(self,kind=None):
        stack = [self]
        while stack:
            node = stack.pop()
            if not kind or node.kind==kind:
                yield node
            stack.extend(reversed(node.children))

    def return_value(self):
        block = self.one('functionBody').one('statement')
        statements = block.by_role('statementList')
        if len(statements)!=1 or statements[0].kind!='ReturnStatement':
            raise ParseError(f'Expected a single return in {self.name}')
        return statements[0].one('expression')

    def record(self):
        return dict(kind=self.kind,slot=self.role,start=self.tree.location(self.start),
                    end=self.tree.location(self.end),attributes=self.attrs)


class Tree:
    def __init__(self,path,text,raw):
        self.path,self.text = path,text
        self.starts = [0]+[m.end() for m in re.finditer('\n',text)]
        self.diagnostics = raw['diagnostics']
        self.context_notes = raw.get('context_notes',[])
        self.wrapped = raw['wrapped']
        self.version = raw['version']
        self.recovered_ranges = 0
        self.subscript_fixes = 0
        self.adaptations = {}
        self.external_headers = {Path(f):depth for f,depth in raw.get('external_headers',{}).items()}
        cached = raw.get('offsets',False)
        nodes = []
        for record in raw['nodes']:
            p,kind,role = record[:3]
            if cached:
                a,b = record[3:5]
            elif p<0:
                a,b = 0,len(text)
            else:
                sl,sc,el,ec = record[3:7]
                a,b = self.offset(sl,sc),self.offset(el,ec)
                if a is None or b is None or b<a:
                    # Missing locations from recovery nodes must never invent source text.
                    a = b = a if a is not None else nodes[p].start
                    self.recovered_ranges += 1
            slot = 5 if cached else 7
            node = Node(self,kind,role,a,b,record[slot] if len(record)>slot else {})
            if p>=0:
                node.parent = nodes[p]
                node.parent.children.append(node)
            nodes.append(node)
        self.root = nodes[0]
        if not cached and self.recovered_ranges:
            # The worker emits an empty, locationless Declarator even for
            # 'using X = int;' and unnamed 'void f(int);'. The grammar makes
            # this child optional. Preserve that fact on the enclosing node.
            for n,rec in zip(nodes,raw['nodes']):
                if (n.kind=='Declarator' and not n.children and rec[3:7]==[0,0,0,0]
                        and n.parent.kind in ('TypeId','ParameterDeclaration')):
                    n.parent.children.remove(n)
                    n.parent.attrs['omittedDeclarator'] = True
                    self.recovered_ranges -= 1
        if cached:
            self.headers = {Path(f):depth for f,depth in raw['headers'].items()}
            self.adaptations = raw['adaptations']
            self.recovered_ranges,self.subscript_fixes = raw['fixes']
            return
        for sub in self.root.walk('SubscriptExpression'):
            self._subscript(sub)

    def snapshot(self):
        """Store the adapted tree, preserving editor offsets without copying source."""
        ids,rows = {},[]
        for n in self.root.walk():
            ids[n] = len(rows)
            row = [ids.get(n.parent,-1),n.kind,n.role,n.start,n.end]
            if n.attrs:
                row.append(n.attrs)
            rows.append(row)
        return dict(offsets=True,nodes=rows,version=self.version,wrapped=self.wrapped,
                    diagnostics=self.diagnostics,adaptations=self.adaptations,context_notes=self.context_notes,
                    fixes=[self.recovered_ranges,self.subscript_fixes],
                    headers={str(p):depth for p,depth in self.headers.items()},
                    external_headers={str(p):depth for p,depth in self.external_headers.items()})

    def _subscript(self,sub):
        # C++23 a[i,j] has two arguments. a[(i,j)] has a NestedExpression.
        # Leave comma nodes inside parentheses, calls and lambdas intact.
        indices = sub.by_role('indexExpression')
        if len(indices)!=1:
            return
        pending,flat = indices[:],[]
        while pending:
            item = pending.pop()
            if item.kind=='BinaryExpression' and item.attrs.get('opLoc')==',':
                left,right = item.by_role('leftExpression'),item.by_role('rightExpression')
                if len(left)!=1 or len(right)!=1:
                    return
                pending.extend((right[0],left[0]))
            else:
                flat.append(item)
        if len(flat)>1:
            i = sub.children.index(indices[0])
            sub.children[i:i+1] = flat
            for item in flat:
                item.role,item.parent = 'indexExpression',sub
            self.subscript_fixes += 1

    def offset(self,line,column):
        if not (0<line<=len(self.starts) and column>0):
            return None
        pos = self.starts[line-1]+column-1
        end = self.starts[line]-1 if line<len(self.starts) else len(self.text)
        return pos if pos<=end else None

    def location(self,pos):
        line = bisect_right(self.starts,pos)
        prefix = self.text[self.starts[line-1]:pos]
        return dict(line=line,column=len(prefix)+1,utf8=len(prefix.encode('utf-8')),
                    utf16=len(prefix.encode('utf-16-le'))//2)

    def at(self,line,column):
        pos = self.offset(line,column)
        if pos is None:
            raise ParseError('invalid source position')
        # A name and its IdExpression often have the exact same span.
        # Prefer the leaf for editor navigation in that case.
        # Index a completed tree lazily. One bucket per 256 source characters
        # preserves walk order even for nodes recovered outside a parent span.
        if not hasattr(self,'_spans'):
            self._spans = {}
            for n in self.root.walk():
                for block in range(n.start>>8,((n.end-1)>>8)+1):
                    self._spans.setdefault(block,[]).append(n)
        hits = [n for n in self._spans.get(pos>>8,()) if n.start<=pos<n.end]
        return sorted(reversed(hits),key=lambda n:n.end-n.start)

    def function(self,name,line=None):
        matches = [n for n in self.root.walk('FunctionDefinition')
                   if (line is None or n.line==line) and n.name==name]
        if len(matches)!=1:
            raise ParseError(f'Expected one definition of {name}, found {len(matches)}')
        return matches[0]

    def require_clean(self):
        for diagnostic in self.diagnostics:
            if diagnostic['category']!='warning':
                raise ParseError(str(diagnostic))
        return self

    def production(self,name='translation-unit',start=0,end=None,**options):
        """Parse a physical source range and retain the document coordinates."""
        from cpp23_chart import grammar_tree
        return grammar_tree(self.text,name,self.path,start,end,editor=self,**options)

    def summary(self):
        counts = Counter(n.kind for n in self.root.walk())
        frontend = 'N4950 Annex A' if self.version=='N4950' else 'cxx-frontend@'+self.version
        return dict(path=self.path,frontend=getattr(self,'editor_frontend',frontend),root=self.root.kind,
                    contextNotes=getattr(self,'context_notes',[]),
                    imports=[n.text for n in self.root.walk('ModuleImportDeclaration')],
                    wrapped=self.wrapped,nodes=sum(counts.values()),kinds=dict(sorted(counts.items())),
                    diagnostics=self.diagnostics,subscript_fixes=self.subscript_fixes,
                    recovered_ranges=self.recovered_ranges,adaptations=self.adaptations)

    def dump(self,root=None):
        indices,rows = {},[]
        for n in (root or self.root).walk():
            indices[n] = len(rows)
            row = dict(parent=indices.get(n.parent),**n.record())
            if not n.children:
                row['spelling'] = n.text
            rows.append(row)
        return dict(summary=self.summary(),nodes=rows)


def _receive(pipe,queue):
    try:
        for line in pipe:
            queue.put(line)
    finally:
        queue.put(None)


class Parser:
    """One worker per context. If a buffer aborts the front end, discard the worker."""
    def __init__(self,timeout=20):
        self.timeout = timeout
        self._proc = None
        self._lock = Lock()

    def _start(self):
        node = shutil.which('node.exe') or shutil.which('node')
        if not node:
            raise ParseError('Node.js is required for the C++ syntax worker')
        self._proc = subprocess.Popen([node,str(WORKER)],stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE,creationflags=getattr(
                                          subprocess,'CREATE_NO_WINDOW',0))
        self._out = Queue()
        self._reader = Thread(target=_receive,args=(self._proc.stdout,self._out),daemon=True)
        self._reader.start()

    def parse(self,text,path='buffer.ixx',profile=None,*,owner=None,unobserved=False):
        from cpp23_projection import editor_projection
        from cpp_environment import vendor_macros
        text = text.removeprefix('\ufeff')
        # A second full parse is costly for generated translation units.
        # Discover witnessed attributes first on large header consumers.
        macros = vendor_macros(path,text) if len(text)>128*1024 and '#include' in text else {}
        tree = adapted(self,path,text,profile,macros)
        if not macros and tree.external_headers and any(d['category']=='syntax' for d in tree.diagnostics):
            macros = vendor_macros(path,tree.text)
            if macros:
                retry = adapted(self,path,tree.text,profile,macros)
                if len(retry.diagnostics)<len(tree.diagnostics):
                    tree = retry
        if tree.diagnostics and any(s.lower() in ('.inl','.inc','.ipp') for s in Path(path).suffixes):
            from cpp_context_tree import statement_fragment
            repaired=statement_fragment(self,tree,profile)
            if repaired:return repaired
        if tree.diagnostics:
            from cpp_fast_bind import refine
            tree=refine(self,tree,profile,owner,unobserved)
        return editor_projection(self,tree,profile)

    def parse_production(self,text,production='translation-unit',path='buffer.cpp',**options):
        from cpp23_chart import grammar_tree
        return grammar_tree(text,production,path,**options)

    def parse_source(self,text,path='buffer.cpp',profile=None,**options):
        """Parse a whole TU after expansion, reporting physical source spans."""
        from cpp23_projection import project
        try:
            view = project(self,text.removeprefix('\ufeff'),path,profile,with_crt=True)
        except ValueError as exc:
            raise ParseError(str(exc)) from exc
        return view.restore(self.parse_production(view.expanded,'translation-unit',path,**options))

    def _exchange(self,text,path,**options):
        text = text.removeprefix('\ufeff')
        message = json.dumps(dict(path=str(path),text=text,**options),ensure_ascii=False).encode()+b'\n'
        with self._lock:
            if self._proc is None:
                self._start()
            try:
                self._proc.stdin.write(message)
                self._proc.stdin.flush()
                line = self._out.get(timeout=self.timeout)
                if not line:
                    raise ParseError('C++ syntax worker stopped')
                raw = json.loads(line)
                if 'error' in raw:
                    raise ParseError(raw['error'])
            except (Empty,OSError,ValueError,ParseError) as exc:
                self.close()
                raise ParseError('Could not parse buffer: '+(str(exc) or 'timeout')) from exc
        return raw

    def _parse_raw(self,text,path):
        text = text.removeprefix('\ufeff')
        return Tree(str(path),text,self._exchange(text,path))

    def close(self):
        if not self._proc:
            return
        p,self._proc = self._proc,None
        try:
            p.stdin.close()
        except BrokenPipeError:
            pass
        try:
            p.wait(timeout=1)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        self._reader.join(1)
        p.stdout.close()

    def __enter__(self):
        return self

    def __exit__(self,*exc):
        self.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('file',help='source path, or - for an unsaved UTF-8 buffer')
    ap.add_argument('--production',help='C++23 Annex A grammar entry instead of the editor AST')
    ap.add_argument('--expand',action='store_true',help='expand macros before translation-unit grammar parsing')
    ap.add_argument('--recover',action='store_true',help='preserve malformed declarations as error nodes')
    ap.add_argument('--alternative',type=int,help='1-based outer alternative for --production')
    group = ap.add_mutually_exclusive_group()
    group.add_argument('--dump',action='store_true',help='full flat tree with parent indices')
    group.add_argument('--at',nargs=2,type=int,metavar=('LINE','COLUMN'),help='1-based code points')
    opts = ap.parse_args()
    raw = sys.stdin.buffer.read() if opts.file=='-' else Path(opts.file).read_bytes()
    with Parser() as parser:
        source = raw.decode('utf-8-sig')
        if opts.recover and not opts.expand and opts.production!='translation-unit':
            ap.error('--recover requires --expand or --production translation-unit')
        if opts.expand:
            if opts.production or opts.alternative is not None:
                ap.error('--expand takes the complete source without --production or --alternative')
            try:
                tree = parser.parse_source(source,opts.file,recover=opts.recover)
            except ParseError as exc:
                ap.error(str(exc))
        elif opts.production:
            try:
                tree = parser.parse_production(source,opts.production,opts.file,alternative=opts.alternative,recover=opts.recover)
            except ParseError as exc:
                ap.error(str(exc))
        else:
            if opts.alternative is not None:
                ap.error('--alternative requires --production')
            tree = parser.parse(source,opts.file)
    if opts.at:
        doc = dict(diagnostics=tree.diagnostics,at=[dict(**n.record(),preview=n.text[:140])
                                                    for n in tree.at(*opts.at)])
    else:
        doc = tree.dump() if opts.dump else tree.summary()
    print(json.dumps(doc,ensure_ascii=False,indent=2))


if __name__=='__main__':
    # The lazy grammar entry imports Tree and ParseError from this module.
    sys.modules.setdefault('cpp_ast',sys.modules[__name__])
    main()
