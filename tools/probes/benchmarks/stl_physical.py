"""Physical-target audit of the fixed MSVC header corpus. Never imported by Kwon.

Review files are test inputs. A source or SDK change must be reviewed again.
Use after stl_coverage.py with the same pair/scope checks as the baseline.
"""
from collections import Counter,defaultdict
import csv, json, re, sys
import hashlib
from pathlib import Path
from stl_coverage import HISTORY,SUITE,BASE,read

REPORT=HISTORY/'reports'/SUITE
ROOT=BASE/'stdlib-f12'/'native'
SYMBOLS=ROOT/'symbol-audit'
HERE=Path(__file__).parent
OLD='round30'
from functools import lru_cache

def inputs():
    # Check the physical files as well as the run ID. The expectations use
    # header basenames, so ambiguous basenames invalidate the review.
    seen={}
    for item in json.loads((ROOT/'manifest.json').read_bytes())['files']:
        path=Path(item['path'])
        st=path.stat()
        if path.name in seen or st.st_mtime_ns!=item['time'] or st.st_size!=item['size']:
            raise ValueError('Conflicting header identity or stale SDK: '+str(path))
        seen[path.name]=path
    return seen

@lru_cache(maxsize=None)
def lines(path):
    return Path(path).read_text(encoding='utf-8-sig',errors='replace').splitlines()

def text(path,line,col,word):
    row=lines(path)[line-1]
    offset=len(row.encode('utf-16-le')[:(col-1)*2].decode('utf-16-le'))
    if row[offset:offset+len(word)]!=word:raise ValueError((path,line,col,word))
    return row[:offset],row[offset+len(word):]

def exclude(site,group,decl,macros):
    path,line,col,w=site
    file=Path(path).name
    pre,post=text(*site)
    at=[d for d in decl.get(w,()) if d[:3]==[file,line,col]]
    how='; '.join(sorted(set(d[3] for d in at)))
    if group=='compiler_symbol' and w not in macros and not at:
        return 'predefined','Compiler declaration with no file, no SDK macro definition'
    if group=='attribute' and w in ('noalias','noreturn','override','noinline','allocator','fallthrough',
            'maybe_unused','align','novtable','selectany','empty_bases') and not at:
        return 'language','Attribute or contextual specifier, no reference cursor'
    if group in ('declaration','same_source','unit_diagnostics') and at:
        for d in at:
            if not d[6] and d[3]!='FUNCTION_DECL':return
            if d[3]=='PARM_DECL':continue
            other=[j for j in decl[w] if j[:3]!=d[:3] and j[5] and j[5]==d[5]]
            if other:
                # Both inline bodies are definitions with different constraints.
                if not (file=='ranges' and w=='end' and d[4]=='cartesian_product_view'
                        and all(j[6] for j in other) and 'requires _Cartesian_product_is_common' in lines(path)[line]):
                    return
        return 'only_declaration',how+' at this spelling, no separate declaration/definition'
    if group=='self_symbol' and re.search(r'(?:\bclass|\bsize_t|auto&)(?:\.\.\.)?\s+$|\[&,\s*$',pre):
        return 'lambda_declaration','Lambda parameter, template parameter or init-capture declaration'
    if group in ('same_source','unit_diagnostics','expression','macro','unannotated') and not at and (
            w.startswith('__builtin_') or w in ('__FILE__','__LINE__','__assume','__has_builtin',
                                                '_NATIVE_WCHAR_T_DEFINED','__cpp_char8_t')) and w not in macros:
        return 'builtin','Compiler intrinsic or predefined macro with no source definition'
    if group=='stringized' and '_RNG_REQUIRE_' in pre:
        return 'literal','First macro argument is used only in a diagnostic string (#)'
    if group in ('stringized','unannotated') and '_CRT_OBSOLETE(' in pre and not decl.get(w):
        return 'literal','Obsolete API warning label only, no declaration in these SDK headers'
    if group=='unannotated':
        if w=='_Size' and re.search(r'\b_\w+_\([^)]*$',pre) and file!='tchar.h':
            return 'annotation','SAL argument for implicit array extent, not a written parameter'
        if file=='fenv.h' and w=='MSFT' and post.startswith(':4499495'):
            return 'literal','Issue ID in optimization pragma'
        if file=='tchar.h' and '__DEFINE_CPP_OVERLOAD_INLINE_' in pre and w in (
                '_Count','_Dst','_Locale','_Source','_Value','_MaxCount'):
            return 'macro_parameter','Parameter introduced by the overload macro, not a function reference'
    return None

def cases():
    # A review row constrains the source header, token and optional source
    # lines, then names independently checked declaration lines. A target
    # must also have that spelling at a declaration cursor.
    result=defaultdict(list)
    for path in sorted(HERE.glob('physical_*.txt')):
        for n,s in enumerate(path.read_text(encoding='utf8').splitlines(),1):
            if not s.strip() or s.startswith('#'):continue
            names,*pairs=s.split()
            for f in names.split(','):
                for pair in pairs:
                    key,value=pair.split('=')
                    w,_,ranges=key.partition('@')
                    sites=set(map(int,ranges.split(','))) if ranges else set()
                    targets=set()
                    for token in value.split('+'):
                        header,sep,rows=token.rpartition('/')
                        for line in rows.split(','):
                            targets.add((header if sep else f,int(line)))
                    result[f,w].append((sites,targets,path.name+'#'+str(n)))
    return result

def approved(site,decl,manual):
    path,line,col,w=site
    file=Path(path).name
    pre,post=text(*site)
    tests=manual[file,w]
    if file.endswith('.h') or file=='__msvc_stdlib.hpp':
        if re.search(r'\b_CRT_(?:NONSTDC_DEPRECATE|INSECURE_DEPRECATE(?:_MEMORY)?)\(\s*$',pre):
            crt=[d for d in decl.get(w,()) if d[3]=='FUNCTION_DECL' and not d[4] and d[5].startswith('c:@F@')]
            local=[d for d in crt if d[0]==file]
            if len(local or crt)==1:
                d=(local or crt)[0]
                return {(d[0],d[1],d[2])},'C linkage declaration of recommended replacement'
    for sites,targets,label in tests:
        if sites and line not in sites:continue
        coords=set()
        for f,l in targets:
            columns={d[2] for d in decl.get(w,()) if d[:2]==[f,l] and d[3] not in (
                'TEMPLATE_TYPE_PARAMETER','TEMPLATE_NON_TYPE_PARAMETER') and (d[3]!='PARM_DECL'
                or (file,w)==('istream','_Size') or (file,w)==('regex','_Outer_rep'))}
            if len(columns)!=1:break
            coords.add((f,l,next(iter(columns))))
        if len(coords)==len(targets):
            return coords,label
    return None,None

def parse(targets,w):
    result=set()
    for p in targets.split(' | '):
        if not p:continue
        path,line,col=p.rsplit(':',2)
        if HEADERS.get(Path(path).name)!=Path(path):
            raise ValueError('Target outside measured SDK: '+path)
        text(path,int(line),int(col),w)
        result.add((Path(path).name,int(line),int(col)))
    return result

def open_receiver(site):
    # An SDK inventory cannot establish a complete candidate set for a
    # user-provided lock, formatter or iterator. Keep its evidence for review.
    path,_,_,w=site
    file=Path(path).name
    return ((file in ('iterator','xutility','flat_map') and w in ('_Seek_to','_Verify_offset'))
            or (file=='mutex' and w in ('try_lock','lock','unlock'))
            or (file in ('format','__msvc_ranges_tuple_formatter.hpp') and w=='set_debug_format')
            or (file=='safeint.h' and w=='Cast'))

def no_proof(site,row,observed):
    previous=parse(row['reference'],site[3])
    if previous:
        if previous==observed:return 'Matches one reference but conflicts with earlier evidence'
        if previous<observed:return 'Additional candidates not independently confirmed'
        if observed<previous:return 'Fewer candidates than previous reference; completeness unresolved'
        return 'Different candidates; prior reference not independently corroborated'
    if site[3] in ('fetch_add','fetch_sub') and Path(site[0]).name in ('atomic','pplinterface.h'):
        return 'Integral and floating-point specializations not independently disambiguated'
    return 'No independent target set for this expression'

def run(name):
    global HEADERS
    HEADERS=inputs()
    folder=REPORT/name
    info=json.loads((folder/'coverage.json').read_bytes())
    if info['total']!=297223 or info['additional_hand_checked']<170:raise ValueError('Incomplete comparison')
    old=dict(read(REPORT/OLD/'remaining.csv'))
    remaining=dict(read(folder/'remaining.csv'))
    decl=json.loads((SYMBOLS/'decl.json').read_bytes())
    macros=json.loads((SYMBOLS/'macro.json').read_bytes())
    manual=cases()
    tally=defaultdict(Counter)
    records=[]
    for site in sorted(old.keys()|remaining.keys()):
        prev=old.get(site,{}).get('reason','new')
        row=remaining.get(site)
        exempt=exclude(site,prev,decl,macros)
        if not row:
            if exempt:raise ValueError('Excluded position now returned a target '+str(site))
            status='confirmed_by_suite'
            why='Covered in full suite'
            row={}
        elif exempt and not row['actual']:
            status='excluded'
            why=' / '.join(exempt)
        else:
            ref,evidence=approved(site,decl,manual)
            observed=parse(row['actual'],site[3])
            if prev=='candidate_difference' and w_has_debug_variant(site[3]):
                # The Debug and Release iterator bases are different records.
                # Both need to be present when both profiles supplied evidence.
                ref=parse(row['reference'],site[3])
                evidence='Separate release and debug container bases'
            if ref and observed==ref and open_receiver(site):
                status='unverified'
                why='Template arguments needed to verify the full candidate set / '+evidence
            elif ref and observed==ref:
                status='confirmed_by_review'
                why=evidence
            else:
                status='missing' if not observed else ('different' if ref else 'unverified')
                why=(evidence+' '+str(sorted(ref))) if ref else (
                    no_proof(site,row,observed) if observed else row['reason'])
        origin={'earlier_reference_differs':'differences','candidate_difference':'differences',
                'no_reference':'uncertain','new':'new'}.get(prev,'missing')
        tally[origin][status]+=1
        records.append((*site,origin,prev,status,why,row.get('actual',''),row.get('reference','')))
    counts=sum(tally.values(),Counter())
    if counts['confirmed_by_suite']+len(remaining)!=len(records):raise ValueError('Unbalanced rows')
    excluded=Counter(t[7].split(' / ')[0] for t in records if t[6]=='excluded')
    misses=counts['missing']+counts['different']+counts['unverified']
    verified=info['with_hand_checks']+counts['confirmed_by_review']
    denom=info['total']-counts['excluded']
    if verified+misses!=denom:raise ValueError('Unbalanced total')
    evidence=[HERE/'stl_physical.py',HERE/'stl_symbols.py',*sorted(HERE.glob('physical_*.txt')),
              SYMBOLS/'decl.json',SYMBOLS/'macro.json',ROOT/'manifest.json']
    result=dict(name=name,total=info['total'],excluded=counts['excluded'],exclusions=excluded,
        eligible=denom,original_confirmed=info['with_hand_checks'],new_reviews=counts['confirmed_by_review'],
        verified=verified,unresolved=misses,percent=100*verified/denom,original_percent=100*verified/info['total'],
        allowed=denom//1000,goal=misses*1000<=denom,cohorts=tally,
        digests={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in evidence})
    for file,labels in [('physical',None),('excluded',{'excluded'}),('open',{'missing','different','unverified'})]:
        with (folder/(file+'.csv')).open('w',encoding='utf-8-sig',newline='') as out:
            wr=csv.writer(out)
            wr.writerow(['file','line','column','word','cohort','original','status','evidence','actual','original_reference'])
            wr.writerows(t for t in records if not labels or t[6] in labels)
    (folder/'physical.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    print(json.dumps(result,indent=2))
    return result['goal']

def w_has_debug_variant(word):
    return word in ('_Alloc_proxy','_Getcont','_Orphan_all')

if __name__=='__main__':sys.exit(0 if run(sys.argv[1]) else 1)
