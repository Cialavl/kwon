"""Measure Annex A on the reference corpus, separately from the editor AST.

Preprocessing uses original source. The historical translation-unit raw-input
score is preserved. A separate pass expands active source with mapped tokens.
Never replace or change any of the archived files.
"""
from atexit import register
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from pathlib import Path
import re
import sys
from time import perf_counter
from corpus import ROOT,OUT,read,write,source
sys.path.insert(0,str(ROOT/'mkvoc_type_probe'))
from cpp23_grammar import DIGEST
from cpp23_chart import parse,Branch
from cpp_ast import Parser,ParseError
from cpp23_projection import project


DEST = OUT/'grammar-corpus.json'
INCLUDE = re.compile(r'(?m)^[ \t]*#[ \t]*include[ \t]*(?:<[^>\n]+>|"[^"\n]+")[ \t]*(?://[^\n]*)?$')
DIRECTIVE = re.compile(r'(?m)^[ \t]*(?:#|%:)')
STATES = 600000
PARSER = None


def trial(code,goal):
    try:
        root,states = parse(code,goal,STATES)
    except OverflowError as exc:
        return dict(status='limit',reason=str(exc))
    except ValueError as exc:
        msg = str(exc)
        where = re.search(r'offset (\d+)',msg)
        pos = int(where[1]) if where else 0
        return dict(status='rejected',reason=msg,line=code.count('\n',0,pos)+1,offset=pos)
    stack = [root]
    choices = set()
    misplaced = 0
    while stack:
        node = stack.pop()
        if node.choice:
            choices.add(f'{node.name}/{node.choice}')
        for child in node.children:
            if not node.start<=child.start<=child.end<=node.end:
                misplaced += 1
            if isinstance(child,Branch):
                stack.append(child)
    return dict(status='accepted',states=states,choices=sorted(choices),misplaced=misplaced)


def analyze(task):
    global PARSER
    key,compiled,mode = task
    code = source(key).read_text(encoding='utf-8-sig')
    if mode=='preprocessing':
        return key,trial(code,'preprocessing-file')
    if not compiled:
        return key,dict(status='not_compiled')
    if mode=='expanded':
        if not PARSER:
            PARSER = Parser()
            register(PARSER.close)
        try:
            view = project(PARSER,code,source(key),with_crt=True)
        except (ValueError,ParseError) as exc:
            return key,dict(status='mapping_error',reason=str(exc))
        row = trial(view.expanded,'translation-unit')
        row.update(macros=sorted(view.macros),tokens=len(view.tokens))
        if row['status']=='rejected':
            try:
                restored = view.restore(PARSER.parse_production(view.expanded,limit=STATES,recover=True))
                row.update(diagnostics=restored.diagnostics,
                           errorNodes=len(list(restored.root.walk('error-declaration'))),
                           retained=len(list(restored.root.walk('declaration'))))
            except ParseError as exc:
                row['recoveryError'] = str(exc)
        if 'offset' in row:
            start = row['offset']
            pos = view.span(start,start+1)[0]
            row.update(expandedOffset=start,offset=pos,line=code.count('\n',0,pos)+1)
        return key,row
    body = INCLUDE.sub(lambda m:' '*len(m[0]),code)
    if DIRECTIVE.search(body):
        return key,dict(status='other_directives')
    kind = 'original' if code==body else 'includes_blanked'
    return key,dict(input=kind,**trial(body,'translation-unit'))


def run():
    files = read(OUT/'compile-summary.json')['results']
    hashes = {k:sha256(source(k).read_bytes()).hexdigest() for k in files}
    data = read(DEST) if DEST.is_file() else {}
    report = dict(digest=DIGEST,hashes=hashes,limit=STATES)
    with ProcessPoolExecutor(max_workers=4) as pool:
        for mode in ('preprocessing','translation','expanded'):
            dependencies = ['cpp23_chart.py','cpp23_grammar.py','cpp23_tokens.py','cpp23_recovery.py']
            if mode=='expanded':
                dependencies.extend(('cpp23_projection.py','cpp23_phases.py','cpp_environment.py','cpp23_directives.py',
                                     'ast_frontend/worker.cjs','cpp_ast.py'))
            checksum = sha256(DIGEST.encode()+b''.join(Path(p).read_bytes() for p in
                [__file__,*(ROOT/'mkvoc_type_probe'/p for p in dependencies)])).hexdigest()
            start = perf_counter()
            prior = data.get(mode,{})
            rows = {}
            if prior.get('version')==checksum:
                rows = {k:r for k,r in prior['rows'].items() if k in hashes and
                        data['hashes'][k]==hashes[k] and data['compiled'][k]==files[k]}
            tasks = [(k,v=='compiled',mode) for k,v in sorted(files.items()) if k not in rows]
            for key,row in pool.map(analyze,tasks,chunksize=8):
                rows[key] = row
            counts = dict(Counter(r['status'] for r in rows.values()))
            inputs = dict(Counter((r['input']+'/'+r['status']) for r in rows.values() if 'input' in r))
            choices = sorted({c for r in rows.values() for c in r.get('choices',())})
            report[mode] = dict(version=checksum,counts=counts,inputs=inputs,rows=rows,
                                observed=len(choices),seconds=round(perf_counter()-start,2))
            report['compiled'] = files
            print(mode,counts,inputs,'observed alternatives',len(choices),flush=True)
        write(DEST,report)


if __name__=='__main__':
    run()
