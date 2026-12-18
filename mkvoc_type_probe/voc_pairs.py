"""Find declaration/definition pairs in the tested source set by C++ signature."""
import argparse
from collections import Counter,defaultdict
import csv
from pathlib import Path
from cpp_ast import Parser
from cpp_functions import signature
from cpp_navigation import global_cpp,module_owner
from cpp_symbols import Unit,position
from voc_f12 import data,OUT,ROOT,relative,sources


def index():
    # Keep compact coordinates and signatures, not all syntax trees.
    groups = defaultdict(lambda:defaultdict(list))
    with Parser() as parser:
        for p in sources():
            u = Unit(parser.parse(p.read_text(encoding='utf-8-sig'),p),p)
            for sym in u.declarations.values():
                if sym.kind!='function' or sym.scope.kind in ('block','function'):
                    continue
                sig = signature(sym)
                if sig is None:
                    continue
                owner = '' if global_cpp(sym) else module_owner(u.module)
                if '@anonymous' in sym.scope.path:
                    owner = relative(p)
                pos = position(u.tree,sym.start)
                site = relative(p),pos['line']+1,pos['character']+1
                definition = sym.node.kind=='FunctionDefinition'
                groups[owner,sym.full,sig][definition].append(site)
    return groups


def audit(name):
    folder = OUT/name
    table = {}
    for info in data(folder):
        for l,c,w,k,st,hits in info['rows']:
            if k in ('function','body'):
                table[info['file'],l,c] = {tuple(row[:3]) for row in hits}
    counts = Counter()
    with (folder/'pairs.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['名称','文件','行','列','另一端文件','行','列','结果'])
        for (_,symbol,_),rows in index().items():
            if len(rows.get(False,[]))!=1 or len(rows.get(True,[]))!=1:
                continue
            for direction in (False,True):
                src = rows[direction][0]
                dst = rows[not direction][0]
                if src not in table:
                    continue
                status = 'single' if table[src]=={dst} else 'multi' if dst in table[src] else (
                         'different' if table[src] else 'miss')
                counts[status]+=1
                writer.writerow([symbol,*src,*dst,status])
    print(counts)


if __name__=='__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('run')
    audit(cli.parse_args().run)
