"""Resolve dependent standard-library names using compiled receiver models.

This layer can offer multiple concrete witnesses for an open C++ requirement.
Never query a model index for project code or an unmatched SDK revision.
"""
from collections import defaultdict
from functools import lru_cache
import json
from pathlib import Path
import re

from build_sdk_models import INDEX
from build_std_headers import PCH
import cpp_sdk_contracts as contracts


@lru_cache(maxsize=1)
def load(stamp, revision):
    data = json.loads(INDEX.read_bytes())
    if data['pch']!=revision:
        return {},{}
    files = list(map(Path,data['files']))
    members = defaultdict(set)
    for profile in data['profiles']:
        for group, word, targets in profile['rows']:
            members[group,word].update((files[f],l,c) for f,l,c in targets)
    return set(files),members


def is_storage_constraint(word,pre):
    # Clang also binds the primary template in uninstantiated assertions.
    # Its false enumerator cannot satisfy the constructor precondition.
    return word=='isInt' and bool(re.search(r'static_assert\(\s*details::NumericType<\s*T\s*>::$',pre))


def numeric(word, prefix):
    helper = {'Cast':'SafeCastHelper','Subtract':'SubtractionHelper','Divide':'DivisionHelper',
              'Modulus':'ModulusHelper','IsEquals':'EqualityTest','Addition':'AdditionHelper',
              'Multiply':'MultiplicationHelper'}.get(word)
    if not helper: return
    match = re.search(r'\b'+helper+r'\s*<\s*([\w ]+?)\s*,\s*(\w+)\s*(?:,\s*[\w:]+\s*)?>\s*::$',prefix)
    if not match: return
    left,right = match.groups()
    if left==right: return 'same'
    if word=='Cast':
        if left in ('char','signed char','unsigned char','unsigned __int16'):
            return 'cast-'+{'char':'signed char','unsigned __int16':'unsigned short'}.get(left,left)
        if left=='T' and right=='U': return 'integer'
    if {left,right}=={'T','U'}: return 'numeric'


def protocol(file,word,pre,post,context,scope):
    if file=='safeint.h' and pre.endswith('::'):
        if is_storage_constraint(word,pre): return 'storage'
        return numeric(word,context)
    if file in ('atomic','pplinterface.h') and word in ('fetch_add','fetch_sub'):
        count = contracts.arity(post)
        if file=='atomic' and pre.endswith('_Mem->') and count in (1,2):
            sig = re.findall(r'\b(volatile\s+)?atomic<\w+>\*\s+_Mem\b',context)
            if sig: return 'atomic'+('-volatile' if sig[-1] else '')+('-order' if count==2 else '')
        if file=='pplinterface.h' and pre.endswith('_Target.') and 'atomic<_T>& _Target' in context:
            return 'atomic-scalar' if post.startswith('(_Value)') else 'atomic'
    if file=='algorithm':
        if word in ('min','max') and pre.endswith('(_Ty::') and 'uniform_random_bit_generator' in context:
            return 'engine','urbg'
        if pre.endswith('_Result.') and '_Minmax_vectorized(' in context and word in ('_Min','_Max'):
            return 'vectorized'
    if file=='__msvc_iter_core.hpp' and pre.endswith('_Ty::'):
        if word=='allocator_type': return 'container'
        if word in ('element_type','value_type') and ('same_as<remove_cv_t<' in pre or
                'same_as<remove_cv_t<typename _Ty::value_type>' in context and '_Cond_value_type<' in pre):
            return 'both'
        if word=='element_type': return 'element'
        if word=='iterator_concept': return 'concept'
        if word in ('difference_type','value_type','iterator_category','pointer','reference'):
            return 'iter'
    if file=='__msvc_ranges_to.hpp':
        if pre.endswith('iterator_traits<iterator_t<_Rng>>::'): return 'traits'
        if pre.endswith('_Cont.'):
            if word in ('capacity','reserve','max_size'): return 'capacity'
            if word in ('emplace_back','push_back'): return 'append'
            if word=='insert': return 'hint'
            if word in ('emplace','end'): return 'position'
    if file=='xutility':
        if word=='value_type' and pre.endswith('_Ty::') and '_Allocator_for_container' in context: return 'allocator'
        if word=='element_type' and pre.endswith('_Ty::') and '_Ptr_traits' in context: return 'element'
        if pre.endswith('__t.') or word in ('rbegin','rend') and pre.endswith(('declval<_Ty>().','_Val.')):
            return 'unchecked' if word.startswith('_Unchecked_') else 'range'
        if word=='_Unchecked_begin' and pre.endswith('declval<_Ty>().'): return 'unchecked'
        if word=='_Verify_range' and post.startswith(('(_First, _Last);','(_First._Current, _Last._Get_')):
            return 'verify'
    if file=='ranges':
        if word=='size' and pre.endswith(('_Ty::','_Pat::','remove_reference_t<_Ty>::')): return 'tiny'
        if word=='_Unwrapped' and '_Sentinel' in scope and pre.endswith(('_Last.','move(_Last).')):
            return 'iter', 'sentinel&&' if pre.endswith(').') else 'sentinel&'
        if word=='end' and 'zip_transform_view' in scope and '_Inner_view>&>().' in pre: return 'zip'
        if word=='base' and 'adjacent_transform_view' in scope and pre.endswith('move(_Inner).'): return 'adjacent'
    if file=='filesystem':
        if pre.endswith('_Stringoid::') and '_Stringoid_from_Source' in context: return 'stringoid'
        if pre.endswith('_Position.') and '_Path_iterator' in scope: return 'path'
    if file=='chrono' and word=='ok' and pre.endswith('_At.'): return 'calendar'
    if file=='random':
        if pre.endswith('_Self::') and '_Enable_if_seed_seq_t' in context: return 'engine'
        if word=='seed' and pre.endswith('_Eng.') and post.startswith('(_Seq)'): return 'engine'
        if word=='max' and pre.endswith('numeric_limits<_Ty>::') and 'uniform_real_distribution' in scope: return 'real'
    if file=='memory':
        if word=='get' and pre.endswith('declval<_PxTy>().') and '_Can_stream_unique_ptr' in context: return 'unique'
        if word=='reset' and pre.endswith('_Smart_ptr.') and '_Resettable_pointer' in context: return 'reset'
    if file=='mdspan' and pre.endswith('_Mapping._Map.') and word=='is_exhaustive': return 'mapping'
    if file=='unordered_set' and pre.endswith('_Alloc::') and word=='value_type': return 'allocator'
    if file=='xmemory':
        if word=='value_type' and pre.endswith('_Container::') and '_Container_allocation_minimum' in context:
            return 'asan'
        if word=='deallocate' and pre.endswith('_Al.') and '_Normal_allocator_traits' in scope:
            return 'nondefault-allocator'
        if word=='deallocate' and pre.endswith('_Al.') and post.startswith('(_Ptr, 1)'): return 'allocator','crt-allocator'
        if word=='allocate' and pre.endswith('_Al_.') and post.startswith('(1)'): return 'allocator'
    if file=='mutex' and pre.endswith(('_Pmtx->','_Lk_ptr->')): return 'lock'
    if file=='ppltasks.h':
        if pre.endswith('iterator_traits<_Iterator>::'): return 'traits'
        if pre.endswith('_Result.') and '_mergeVal' in context: return 'merge'
    if file=='flat_map' and pre.endswith(('_Data.keys.','_Data.values.')):
        if word=='insert' and '_STD move(_Val.' in post: return 'flat'
        if word=='size' and '_STL_ASSERT(' in pre: return 'flat'
    if file=='regex' and 'sub_match' in scope and pre.endswith('_Mybase::'): return 'pair'
    if file in ('format','__msvc_ranges_tuple_formatter.hpp','vector'):
        if word=='set_debug_format':
            if pre.endswith('_String_view_formatter.'): return 'view-debug'
            if pre.endswith('_String_formatter.'): return 'string-debug'
            if file=='__msvc_ranges_tuple_formatter.hpp' and pre.endswith('_Underlying.'): return 'view-debug'
            if pre.endswith(('_Underlying.','_Formatter.')): return 'debug-format'
        if word in ('parse','format'):
            if pre.endswith(('__f.','__cf.')) or file=='format' and pre.endswith('_Formatter.') and 'formatter<_FormattedType,' in context: return 'format'
            if pre.endswith(('_String_view_formatter.','_String_formatter.')): return 'text-format'
            if pre.endswith('_Underlying.'):
                if file=='vector': return 'bit-format'
                if file=='__msvc_ranges_tuple_formatter.hpp':
                    if 'formatter<basic_string_view<' in context or post.startswith(('(_Str,','(basic_string<')):
                        return 'text-format'
                    if 'formatter<_RefView<' in context or post.startswith('(_Adaptor.'): return 'sequence-format'


def guard_bodies(entries,paths,read):
    """Follow actual _Tidy_guard<T> uses, including decltype(member)."""
    by_file = defaultdict(list)
    for f,line,col,owners,kind,_ in entries:
        if kind=='CXX_METHOD' and owners:
            by_file[paths[f]].append((line,col,owners[-1]))
    result = set()
    for path,members in by_file.items():
        rows = read(path)
        receivers = set()
        for row in rows:
            use = re.search(r'\b_Tidy_guard<(\w+|decltype\(\w+\))>\s+\w+\s*\{',row)
            if not use: continue
            arg = use[1]
            if arg.startswith('decltype('):
                field = arg[9:-1]
                decl = re.compile(r'^\s*(\w+)(?:<.+>)?\s+'+re.escape(field)+r'\s*;')
                names = {m[1] for s in rows if (m:=decl.match(s))}
                if len(names)!=1: continue
                arg = names.pop()
            receivers.add(arg)
        for owner in receivers:
            out_of_line = re.compile(r'\b'+re.escape(owner)+r'(?:<.+>)?::_Tidy\s*\(')
            bodies = [(path,l,c) for l,c,_ in members if out_of_line.search(rows[l-1])]
            result.update(bodies or [(path,l,c) for l,c,t in members if t==owner])
    return result


def named(file,word,pre,post,context,scope,entries,paths,read):
    # Closed dispatch tables, or declarations with a demonstrable SDK owner.
    family = None
    kind = None
    if file=='safeint_internal.h' and pre.endswith('E::') and word=='SafeIntOnOverflow':
        family = 'SafeIntErrorPolicy_SafeIntException SafeIntErrorPolicy_InvalidParameter SafeIntErrorPolicy_NoThrow'
    elif file in ('locale','xlocale') and pre.endswith('_Facet::') and word in ('id','_Getcat'):
        family = 'codecvt collate ctype messages money_get money_put moneypunct num_get num_put numpunct time_get time_put'
        if word=='id': kind = 'VAR_DECL'
    elif file=='xutility':
        if word in ('_Iterator','_Projection') and pre.endswith('_Ty::') and 'projected<' in pre:
            family = '_Type'
        elif word=='is_unsigned_v' and '_STL_ASSERT(' in context and post.startswith('<'):
            family = 'std'
        elif word=='to_address' and pre.endswith('pointer_traits<_Ty>::'): family = 'pointer_traits'
    elif file=='xmemory':
        if word=='is_transparent' and pre.endswith('_Ty::') and 'concept _Transparent' in pre:
            kind = 'TYPE_ALIAS_DECL'
        elif word=='_Tidy' and pre.endswith('_Target->') and '_Tidy_guard' in scope:
            return guard_bodies(entries,paths,read)
    elif file=='__msvc_iter_core.hpp' and word=='_From_primary' and pre.endswith('_Ty::'):
        family = 'iterator_traits allocator'
    elif file=='variant' and pre.endswith('_Variant_raw_visit1<_Strategy>::') and word=='_Visit':
        family = '_Variant_raw_visit1'
    elif file=='execution' and pre.endswith('remove_reference_t<_ExPo>::') and word=='_Parallelize':
        family = contracts.match(file,word,pre,post,scope,context)
    elif file=='__msvc_string_view.hpp' and pre.endswith('_Traits::') and word in ('compare','find','eq'):
        family = contracts.CHAR_TRAITS
    elif file=='type_traits' and pre.endswith('_Invoker1<_Callable, _Ty1>::') and word=='_Call':
        family = contracts.match(file,word,pre,post,scope,context)
    elif file=='xhash' and pre.endswith('_Traits::') and word=='_Kfn':
        family = '_Umap_traits _Uset_traits'
    elif file=='xstring' and pre.endswith('_Alty_traits::') and word=='select_on_container_copy_construction':
        family = contracts.ALLOC_TRAITS
    elif file=='format' and word in ('_On_dynamic_width','_On_dynamic_precision') and pre.endswith('_At.'):
        if not post.startswith(('(_Auto_id_tag{})','(size_t{})')): return ()
        family = contracts.INTERNAL_FORMAT
    if family is None and not kind: return ()
    owners = set(family.split()) if family else None
    result = set()
    for f,l,c,t,k,args in entries:
        if not t or owners and t[-1] not in owners or kind and k!=kind: continue
        if word in ('_Iterator','_Projection') and '_Projected_impl' not in t: continue
        if word.startswith('_On_dynamic_'):
            sig = read(paths[f])[l-1]
            if 'size_t ' in sig and not post.startswith('(size_t{}'): continue
            if '_Auto_id_tag' in sig and not post.startswith('(_Auto_id_tag{}'): continue
        result.add((paths[f],l,c))
    return result


# When there is an observed specialization, only reconsider a dependent
# expression with an identifiable dispatch or receiver. In particular, a
# discarded branch cannot replace an ordinary resolved function call.
REFINE = {
    'safeint.h': set('isInt IsEquals Cast Divide Multiply Modulus Addition Subtract'.split()),
    'atomic': {'fetch_add','fetch_sub'}, 'pplinterface.h': {'fetch_add','fetch_sub'},
    'algorithm': {'_Min','_Max'}, '__msvc_iter_core.hpp': {'allocator_type','value_type'},
    'variant': {'_Visit'}, 'xhash': {'_Kfn'}, 'xstring': {'select_on_container_copy_construction'},
    'xutility': {'_Verify_range','_Unchecked_begin','_Seek_to','_Unwrapped','_Prevent_inheriting_unwrap'},
    'iterator': {'_Unwrapped','_Seek_to'}, 'type_traits': {'_Call'}, 'random': {'max','seed'},
    '__msvc_string_view.hpp': {'eq','find','compare'}, 'execution': {'_Parallelize'},
    'unordered_set': {'value_type'}, 'mdspan': {'is_exhaustive'}, 'ppltasks.h': {'insert','push_back'},
    'flat_map': {'size','insert'}, 'xmemory': {'allocate','deallocate','_Tidy'}, 'regex': {'swap'},
    'vector': {'parse','format'}, '__msvc_ranges_tuple_formatter.hpp': {'parse','format','set_debug_format'},
    'format': {'parse','format','set_debug_format','_On_dynamic_width','_On_dynamic_precision'},
    'mutex': {'unlock'},
}


def lookup(path,rows,line,col,word,revision,read,existing):
    if existing and word not in REFINE.get(path.name,()): return ()
    if not INDEX.is_file() or not contracts.INDEX.is_file() or not PCH.is_file() or PCH.stat().st_mtime_ns!=revision:
        return ()
    paths,models = load(INDEX.stat().st_mtime_ns,revision)
    if path not in paths: return ()
    names,scopes,records = contracts.inventory(contracts.INDEX.stat().st_mtime_ns,revision)
    if path not in names: return ()
    pre = rows[line-1][:col].rstrip()
    post = rows[line-1][col+len(word):].lstrip()
    context = '\n'.join([*rows[max(0,line-9):line-1],pre])
    scope = max((s for a,b,s in scopes.get(str(names[path]),()) if a<=line<=b),key=len,default=[])
    points = set()
    if path.name=='sal.h' and word in ('__AuToQuOtE','__In_impl_') and re.match(r'\s*__(?:ANNOTATION|PRIMOP)\(',pre):
        # In /analyze declarations these are annotation macros. Include both
        # written implementations if the active preprocessor erased the use.
        for n,s in enumerate(rows[:line-1],1):
            if re.match(r'^\s*#\s*define\s+'+word+r'\b',s): points.add((path,n,s.index(word)+1))
    if path.name=='xlocale' and pre.endswith('_Cvt.') and post.startswith('::'):
        for n in range(line-1,max(0,line-60),-1):
            if re.search(r'\btemplate\s*<',rows[n-1]):
                match = re.search(r'\b(?:class|typename)\s+('+re.escape(word)+r')\b',rows[n-1])
                if match: points.add((path,n,match.start(1)+1))
                break
    if path.name in ('xutility','iterator') and word in ('_Unwrapped','_Seek_to'):
        if word=='_Seek_to' and re.search(r'\b_(?:First|Last|Val|MutIt|Current)\.$',pre) and (
                post.startswith(('(_UResult.', '(_It._Get_current()', '(_It.base()', '(_STD move(_It).','(_STD forward<_Iter>'))):
            points.update(models['iter',word] | models['seek',word])
        if word=='_Unwrapped' and re.search(r'(?:\b_(?:Current|Last|Se)|\bmove\(_(?:Current|Last)\)|forward<\w+>\(_\w+\))\.$',pre):
            points.update(models['iter',word])
            # A path iterator has both const& and && overloads. A forwarding
            # reference admits both. An ordinary named object is an lvalue.
            for f,l,c,t,k,args in records.get(word,()):
                if not t or t[-1]!='_Path_iterator':continue
                target=list(names)[f]
                rvalue = '&&' in read(target)[l-1].partition('_Unwrapped()')[2]
                if 'forward<' in pre or rvalue==('move(' in pre):points.add((target,l,c))
    if word=='_Prevent_inheriting_unwrap' and path.name=='xutility' and pre.endswith('_Iter::'):
        points.update(models.get(('marker',word),()))
        points.update((list(names)[f],l,c) for f,l,c,t,k,_ in records.get(word,()) if k=='TYPE_ALIAS_DECL')
    groups = protocol(path.name,word,pre,post,context,scope)
    for key in ((groups,) if isinstance(groups,str) else (groups or ())):
        points.update(models.get((key,word),()))
    if groups=='format' and word=='parse' and pre.endswith('_Formatter.'):
        points.update(models.get(('trace-parse',word),()))
    points.update(named(path.name,word,pre,post,context,scope,records.get(word,()),list(names),read))
    if existing and points:
        # Keep direct instance bindings when the model supplies only a less
        # specific alternative for a generic concept or a known specialization.
        # A single member constraint and a type-erased formatter do not
        # bound the receiver to the examples in the model matrix. Retain
        # previously bound aliases and custom formatter implementations.
        if (groups=='iter' and word=='value_type') or (groups=='format' and word=='parse' and pre.endswith('_Formatter.')):
            for hit in existing:
                dest=Path(hit['path'])
                at=hit['range']['start']
                if dest not in paths:continue
                row=read(dest)[at['line']]
                prefix=row.encode('utf-16-le')[:2*at['character']].decode('utf-16-le')
                points.add((dest,at['line']+1,len(prefix.encode())+1))
        if path.name in ('pplinterface.h','random') and len(existing)==1 and word!='max':
            if any(Path(h['path'])==f and h['range']['start']['line']==l-1 for h in existing for f,l,c in points):
                return ()
    if any(f==path and l==line and c==col+1 for f,l,c in points): return ()
    return sorted(points)
