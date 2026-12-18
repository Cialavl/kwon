"""Freeze the round-43 historical disagreements from independent sources.

Only source identities and evidence categories come from the issue list.
Neither the old locked answers nor the new editor results generate targets.
"""
from collections import Counter
from contextlib import closing
import csv
import json
from pathlib import Path
import re
import sqlite3
import sys

from stl_dispatch import PROBE
from stl_dispatch_audit import verified_cases
import stl_physical as physical
from stl_coverage import HISTORY, SUITE
sys.path.insert(0,str(PROBE))
from stl_history import ROOT, reports, normal, sdk_context

FIXTURE = PROBE/'stl_baseline_cases.json'
PROOF = 'msvc-stl-baseline'
ORIGINAL = 'round43'
SDK = '4f275dd499c4709920ad00f45f73e6b19adfbccafbd6b4dace7196ed489706de'


def storage_targets(files):
    """All and only integral specializations satisfying the written assertion."""
    f = 'safeint_internal.h'
    types = {}
    for n,row in enumerate(physical.lines(files[f]),1):
        match = re.search(r'template\s*<>\s*class NumericType<([^>]+)>.*\bisInt\s*=\s*true',row)
        if match:
            types[match[1]] = (f,n,row.index('isInt')+1)
    if set(types)!={'char','signed char','unsigned char','short','unsigned short','wchar_t',
                    'int','unsigned int','long','unsigned long','__int64','unsigned __int64'}:
        raise ValueError('Changed integral specialization family')
    return sorted(types.values())


def stream_target(files,line):
    rows = physical.lines(files['__msvc_ostream.hpp'])
    # Follow the last argument's explicit cast before consulting operator<<.
    arg = re.search(r'static_cast<([^>]+)>\(_Val\)',rows[line-1])
    if not arg:
        arg = re.search(r'operator<<\(([\w *]+) _Val\)',next(
            r for r in reversed(rows[:line]) if 'operator<<(' in r))
    if not arg or '_Nput_fac.put(' not in rows[line-1]:
        raise ValueError('Unexpected stream expression')
    header = physical.lines(files['xlocnum'])
    overloads = [(i+1,row.index('put(')+1) for i,row in enumerate(header)
                 if re.search(r'\bput\(',row) and
                 re.search(r'_Elem _Fill,\s*'+re.escape(arg[1])+r' _Val\) const',
                           ' '.join(header[i:i+2]))]
    if len(overloads)!=1:
        raise ValueError((line,arg[1],overloads))
    return [('xlocnum',*overloads[0])], 'num_put::put fourth argument is '+arg[1]


def compiler_evidence():
    # These are the independent compiler columns, not "new"/"current".
    refs = {}
    for filename,field in [('review','holdout'),('expressions','union'),('rechecked','union')]:
        for (p,l,c,w),row in reports(ROOT/ORIGINAL/(filename+'.csv')):
            cell = row[field]
            if cell:
                refs[filename,Path(p).name,l,c,w] = [tuple(t.rsplit(':',2)) for t in cell.split(' | ')]
    return refs


def selections():
    with (HISTORY/'reports'/SUITE/ORIGINAL/'baseline-evidence.csv').open(
            encoding='utf-8-sig',newline='') as stream:
        selected = [(Path(r['file']).name,int(r['line']),int(r['column']),r['word'],r['evidence'])
                    for r in csv.DictReader(stream)]
    if Counter(x[4] for x in selected)!={'current_reference':59,'host_and_fixture':58,'source_review':73}:
        raise ValueError('Unexpected historical cohort')
    with closing(sqlite3.connect((HISTORY/'verified.sqlite3').as_uri()+'?mode=ro',uri=True)) as db:
        keys = {(Path(f).name,l,c,w) for f,l,c,w in db.execute(
            'SELECT file,line,col,word FROM problems WHERE suite=? AND run=?',(SUITE,ORIGINAL))}
    if len(keys)!=190 or keys!={r[:4] for r in selected}:
        raise ValueError('Changed historical identity')
    for l in (418,427,435,442):
        selected.append(('safeint.h',l,51,'isInt','related'))
    return sorted(selected)


def fixtures():
    if json.loads(sdk_context(ROOT))['sdk']!=SDK:
        raise ValueError('Requires the original header snapshot')
    files = physical.inputs()
    physical.HEADERS = files
    decl = json.loads((physical.SYMBOLS/'decl.json').read_bytes())
    manual = physical.cases()
    prior = verified_cases()
    refs = compiler_evidence()
    for f,l,c,w,method in selections():
        site = f,l,c,w
        physical.text(files[f],l,c,w)
        if w=='isInt':
            if 'static_assert( details::NumericType< T >::isInt' not in physical.lines(files[f])[l-1]:
                raise ValueError('Wrong precondition')
            pts = storage_targets(files)
            note = 'Integral storage precondition excludes the false primary and bool, includes native wchar_t and char.'
        elif w=='put':
            pts,note = stream_target(files,l)
        elif method=='host_and_fixture':
            row = prior[site]
            pts,note = row['expected'],row['evidence']
        elif method=='source_review' and not physical.w_has_debug_variant(w):
            pts,basis = physical.approved((files[f],l,c,w),decl,manual)
            if not pts: raise ValueError(('No source proof',site))
            note = 'Receiver and overload family from '+basis
        else:
            if physical.w_has_debug_variant(w):
                pts = [(h,n,col) for h,n,col,_,owner,_,defined in decl[w] if h=='xmemory' and defined and
                       owner in ('_Container_base0','_Container_base12','_Iterator_base0','_Iterator_base12')]
                if len(pts)!=2:raise ValueError(('Missing debug or release base',site,pts))
                note = 'Debug and release iterator or container base declarations.'
            else:
                label = 'review' if f in ('safeint.h','safeint_internal.h') else (
                    'expressions' if ('expressions',*site) in refs else 'rechecked')
                pts = []
                for path,n,col in refs[label,*site]:
                    h = Path(path).name
                    if normal(path)!=normal(str(files[h])):raise ValueError(path)
                    pts.append((h,int(n),int(col)))
                note = ('Concrete compiler instantiations from '+ORIGINAL+'/'+label+
                        '.csv ('+('holdout' if label=='review' else 'union')+'). Finite receiver set.')
        expected = sorted(map(list,pts))
        if not expected or len(set(map(tuple,expected)))!=len(expected):
            raise ValueError(('Invalid target set',site))
        for h,n,col in expected:
            physical.text(files[h],n,col,w)
            if not any(d[:3]==[h,n,col] for d in decl[w]):
                # The uninstrumented array branch is the only branch indexed
                # in the declaration inventory. Check its debug counterpart.
                line = physical.lines(files[h])[n-1]
                if h!='array' or w not in ('_Seek_to','_Unwrapped') or not re.search(
                        r'\bconstexpr (?:void|pointer) '+w+r'\(',line):
                    raise ValueError(('Not a declaration',site,h,n,col))
        yield dict(source=list(site),expected=expected,evidence=note,basis=method)


if __name__=='__main__':
    cases = list(fixtures())
    if sys.argv[1:]==['freeze']:
        FIXTURE.write_text('[\n  '+',\n  '.join(json.dumps(x,separators=(',',':')) for x in cases)+'\n]\n',
                           encoding='utf8')
    elif sys.argv[1:] or cases!=json.loads(FIXTURE.read_bytes()):
        raise ValueError('Fixture differs from source evidence')
    print(Counter(r['basis'] for r in cases))
