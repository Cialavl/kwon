"""Confirm ambiguous C++ calls with MSVC diagnostics on an isolated source copy."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

import msvc_frontend as ms
import voc_clang as cc
from voc_f12 import OUT,ROOT,relative
from voc_overloads import candidates,inputs,load


def flags(file,folder):
    options,env,_ = ms.settings(True,cc.source(file),file)
    if '/reference' in options:
        options = options[:options.index('/reference')]
    build = ms.environment(file).build
    build = Path(build)
    rules = re.findall(r'^build (.+?\.obj): CXX_COMPILER\S* (.+?) (?:\||$)',cc.source(build),re.M)
    objects = [build.parent/p.replace('$:',':').replace('$ ',' ') for p,s in rules
               if Path(s.replace('$:',':').replace('$ ',' '))==file]
    obj, = objects
    mapping = obj.with_suffix('.obj.modmap')
    paths = [build,obj,mapping]
    names = set()
    for tag,path in re.findall(r'^-reference "([\w.:]+)=(.+)"',cc.source(mapping),re.M):
        bmi = (build.parent/path).resolve()
        if not bmi.is_relative_to(build.parent):
            raise ValueError(bmi)
        dest = folder/bmi.name
        if not dest.exists() or dest.read_bytes()!=bmi.read_bytes():
            shutil.copyfile(bmi,dest)
        names.add(tag)
        options.extend(['/reference',tag+'='+str(dest)])
        paths.append(bmi)
    if names!=set(ms.environment(file).references):
        raise ValueError((file,names))
    return options,env,paths


def redeclare(target,word):
    # Only simple, single-line namespace functions with literal defaults.
    # Redeclarations carry a diagnostic marker, never a new overload or body.
    header,line,col = target
    row = cc.physical(header)[line].strip()
    name = re.search(r'\b'+re.escape(word)+r'\s*\(',row)
    if not name or not row.endswith(') {') or not row.startswith('inline '):
        raise ValueError(row)
    prototype = re.sub(r'\s*=\s*(?:\{\}|\d+)(?=\s*[,)])','',row[:-2])
    if '=' in prototype:
        raise ValueError(row)
    namespaces = []
    depth = 0
    for text in cc.physical(header)[:line]:
        text = text.partition('//')[0]
        if found := re.match(r'^namespace ([\w:]+)\s*\{',text):
            if depth!=len(namespaces):
                raise ValueError(text)
            namespaces.append(found[1])
        depth += text.count('{')-text.count('}')
        del namespaces[depth:]
    if depth!=1 or len(namespaces)!=1:
        raise ValueError(namespaces)
    return 'namespace '+namespaces[0]+' { [[deprecated("kwon_overload_'+str(line+1)+'")]] '+prototype+'; }'


def probe(file,sites):
    doc = load(file)
    folder = OUT/'msvc-overloads'/relative(file).replace('/','_')
    folder.mkdir(parents=True,exist_ok=True)
    options,env,extra = flags(file,folder)
    deps = list(inputs(file,doc))+extra
    source = cc.source(file)
    boundary = re.search(r'(?m)^module\s+[\w.:]+\s*;',source)
    if not boundary:
        raise ValueError(file)
    markers = {}
    declarations = []
    for (l,c,w),choices in sites.items():
        for target in sorted(choices):
            declarations.append(redeclare(target,w))
            markers[target[1]+1] = target
    if len(markers)!=len(declarations):
        raise ValueError('marker conflict')
    # Restore line numbers before entering the module implementation.
    prefix = source[:boundary.start()]
    new = prefix+'\n'.join(declarations)+'\n#pragma warning(1:4996)\n#line '+str(prefix.count('\n')+1)+'\n'+source[boundary.start():]
    copy = folder/file.name
    cc.write(copy,new)
    run = subprocess.run([*options,str(copy)],env={**env,'VSLANG':'1033'},cwd=folder,
                         stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=160)
    log = run.stdout.decode('utf8',errors='replace')
    (folder/'diagnostics.txt').write_text(log,encoding='utf-8')
    print(file.name,'status',run.returncode,[x[:182] for x in log.splitlines() if 'kwon_overload_' in x or 'error C' in x][:5],flush=True)
    if run.returncode:
        raise ValueError('MSVC did not accept the isolated copy')
    records = []
    for (l,c,w),choices in sites.items():
        matches = []
        for line in log.splitlines():
            m = ms.LOCATION.match(line)
            if not m or m[5]!='C4996' or Path(m[1])!=copy or int(m[2])!=l+1 or not m[3]:
                continue
            if ms.diagnostic_column(cc.physical(file)[l],int(m[3]))!=c:
                continue
            if tag := re.search(r'kwon_overload_(\d+)',m[6]):
                matches.append(markers[int(tag[1])])
        target, = matches
        if target not in choices:
            raise ValueError(target)
        p,a,b = target
        records.append([relative(file),l,c,w,relative(p),a,b,'msvc-selected',cc.physical(p)[a].strip(),file.name,'MSVC C4996'])
    data = dict(consumer=relative(file),errors=[],records=records,conflicts=[],
                digest=hashlib.sha256(source.encode()).hexdigest(),
                inputs=[[str(p),p.stat().st_mtime_ns,p.stat().st_size] for p in deps])
    out = OUT/'overload-traces'/(relative(file)+'.msvc.json')
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')


if __name__=='__main__':
    from voc_overloads import plan
    cases,_ = plan()
    for file,rows in cases.items():
        errors = load(file)['sample']
        sites = {s:t for s,t in rows.items() if any("call to '"+s[2]+"' is ambiguous" in e for e in errors)}
        if sites:
            probe(file,sites)
