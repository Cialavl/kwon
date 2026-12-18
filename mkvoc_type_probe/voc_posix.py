"""Index C header symbols for a Windows-inactive POSIX branch without linking."""
import argparse
from collections import defaultdict
from pathlib import Path
import re
import json
from hashlib import sha256

from cpp23_tokens import LEXEME
import voc_clang as cc
from voc_f12 import ROOT,OUT,relative
from voc_specializations import supplement


def collect(file,sysroot):
    code = cc.source(file)
    doc = json.loads((cc.CACHE/(relative(file)+'.json')).read_bytes())
    if sha256(code.encode()).hexdigest()!=doc['digest']:
        raise ValueError('outdated branch index')
    lines = code.split('\n')
    include = sysroot/'usr/include'
    roots = [include/'x86_64-linux-gnu',include,cc.LLVM/'lib/clang/23/include']
    args = ['-target','x86_64-linux-gnu','-x','c++','-std=c++23','-nostdinc',
            '-U_GNU_SOURCE','-D_DEFAULT_SOURCE','-D_POSIX_C_SOURCE=200809L',
            *('-I'+str(p) for p in roots)]
    headers,uses = [],[]
    for first,last in doc['inactive']:
        # Only handle the direct opposite of a Windows condition. A different
        # platform's headers must not leak into unrelated #if branches.
        if lines[first-1].strip()!='#else':
            continue
        directive = next((s for s in reversed(lines[:first-1]) if s.lstrip().startswith('#if')),'')
        if not re.fullmatch(r'\s*#\s*(?:ifdef\s+_WIN32|if\s+defined\s*\(\s*_WIN32\s*\))\s*',directive):
            continue
        for line in range(first,last-1):
            row = lines[line]
            header = cc.INCLUDE.fullmatch(row.strip())
            if header:
                name = Path(header[1])
                if name.anchor or '..' in name.parts or not any((d/name).is_file() for d in roots[:2]):
                    raise ValueError('missing sysroot header '+header[1])
                headers.append(row)
                continue
            tokens = [t for t in LEXEME.finditer(row) if t.lastgroup not in ('space','comment')]
            for i,t in enumerate(tokens):
                if t.lastgroup!='name' or (i and tokens[i-1][0] in ('.','->','::')):
                    continue
                call = i+1<len(tokens) and tokens[i+1][0]=='('
                if call or t[0].isupper():
                    uses.append((line,len(row[:t.start()].encode('utf-16-le'))//2,t[0],call))
    if not headers:
        raise ValueError('no POSIX includes in disabled branches')
    def parse(rows):
        tu = cc.idx.parse(str(file),args=args,unsaved_files=[(str(file),'\n'.join(rows)+'\n')],options=513)
        errors = [str(d) for d in tu.diagnostics if d.severity>=3]
        if errors:
            raise ValueError(errors[:5])
        return tu
    tu = parse(headers)
    available = set()
    for node in tu.cursor.walk_preorder():
        if node.kind.name in ('FUNCTION_DECL','MACRO_DEFINITION') and node.location.file:
            available.add((node.spelling,node.kind.name=='FUNCTION_DECL'))
    probes = list(headers)
    selected = {}
    for site in uses:
        _,_,name,call = site
        if (name,call) not in available:
            continue
        prefix = 'auto __symbol_'+str(len(probes))+' = '+('&::' if call else '')
        selected[len(probes)+1] = (site,len(prefix)+1)
        probes.append(prefix+name+';')
    tu = parse(probes)
    rows = defaultdict(set)
    for line,(site,col) in selected.items():
        loc = cc.ci.SourceLocation.from_position(tu,tu.get_file(str(file)),line,col)
        ref = cc.ci.Cursor.from_location(tu,loc).referenced
        if ref and ref.spelling==site[2] and ref.location.file:
            target = cc.destination(ref,site[2],{})
            if target and target[0].is_relative_to(include):
                rows[site[:3]].add(target)
    if len(rows)!=len(selected):
        raise ValueError(('missing verified declaration',selected,rows))
    deps = {Path(str(x.include)) for x in tu.get_includes() if x.include}
    supplement(file,rows,deps,'posix',headers=headers,target='x86_64-linux-gnu',
               roles=[[*site[:3],'function' if site[3] else 'macro'] for site,_ in selected.values()])


if __name__=='__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('file')
    cli.add_argument('--sysroot',type=Path,default=OUT.parent/'sysroots/linux-amd64')
    args = cli.parse_args()
    cc.init()
    collect(ROOT/args.file,args.sysroot)
