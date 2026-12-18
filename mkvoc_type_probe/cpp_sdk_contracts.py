"""Last-resort, declaration-only navigation for the MSVC STL.

Some dependent names (especially concepts, noexcept and discarded branches)
do not have a selected specialization. Return the physical declarations on
the library types modeling the receiver, never fabricate a source coordinate.
This is not overload resolution for an arbitrary user-defined template.
"""
from functools import lru_cache
import json
from pathlib import Path
import re

from build_sdk_members import INDEX
from build_std_headers import PCH

TYPES={'CLASS_TEMPLATE','CLASS_DECL','STRUCT_DECL','CLASS_TEMPLATE_PARTIAL_SPECIALIZATION'}
ALLOC_TRAITS='_Normal_allocator_traits _Default_allocator_traits'
CHAR_TRAITS='_Char_traits _WChar_traits _Narrow_char_traits'
INVOKE='_Invoke_traits_common _Invoke_traits_zero _Invoke_traits_nonzero'
CHRONO='chrono __msvc_chrono.hpp'
TIME_CLOCKS='steady_clock system_clock'
SEQUENCE='vector deque'
LINKS={'list':'_List_node','forward_list':'_Flist_node','xtree':'_Tree_node',
       'xhash':'_List_node','unordered_map':'_List_node','xnode_handle.h':'_Tree_node _List_node'}
INTERNAL_FORMAT='_Specs_checker _Specs_setter _Dynamic_specs_handler _Specs_handler _Format_handler _Format_checker ' \
                '_Width_adapter _Id_adapter _Precision_adapter _Chrono_specs_setter _Fill_align_and_width_specs_setter ' \
                '_Tuple_format_specs_setter'
# Models of the implementation's iterator protocols. A generic iterator
# may lack the optimization entirely; only declarations present in this
# SDK are offered. Sentinels are distinct from iterator objects.
ITERATORS=' '.join('_'+n+'_'+k for n in ('Array','Deque','Flist','List','Span','String','String_view','Vector')
                  for k in ('const_iterator','iterator'))+' _Path_iterator _Tree_const_iterator _Tree_iterator'

@lru_cache(maxsize=1)
def inventory(stamp,revision):
    data=json.loads(INDEX.read_bytes())
    if data['pch']!=revision:
        return {},{},{}
    paths={Path(p):n for n,p in enumerate(data['files'])}
    return paths,data['scopes'],data['records']


def macro_argument(path,word,revision,*,allow_type=False):
    """Use only unambiguous globals in the SDK containing this macro call."""
    if not INDEX.is_file() or not PCH.is_file() or PCH.stat().st_mtime_ns!=revision:
        return
    paths,_,records=inventory(INDEX.stat().st_mtime_ns,revision)
    # Standalone compatibility headers need not be part of the PCH. A
    # header in another toolset must never reuse this declaration table.
    if path not in paths and not any(p.parent==path.parent for p in paths):
        return
    files=list(paths)
    kinds={'FUNCTION_DECL','TYPEDEF_DECL'} if allow_type else {'FUNCTION_DECL'}
    candidates={(files[f],l,c) for f,l,c,owners,kind,_ in records.get(word,())
                if not owners and kind in kinds}
    local={p for p in candidates if p[0]==path}
    choices=local or candidates
    if len(choices)==1:
        return next(iter(choices))

def match(file,word,pre,post,scope,context):
    """Return possible owner types of a dependent expression, not member names."""
    if re.search(r'allocator_traits\s*<[^;]*>\s*::$',pre):
        return ALLOC_TRAITS
    if re.search(r'(_Al|_New_alloc|_Alloc)\.$|declval<(?:const )?_Alloc&>\(\)\.$',pre):
        return 'allocator polymorphic_allocator scoped_allocator_adaptor'
    if re.search(r'(_Alloc|_Alnode|_Alty)::(?:value_type::)?$',pre):
        return 'allocator polymorphic_allocator'
    if word in ('first','second') and pre.endswith('.') and file in (
            'unordered_map','xtree','xmemory','regex','flat_map'):
        return 'pair'
    if file in LINKS:
        if word in ('_Left','_Right','_Color','_Next','_Prev','_Myval') and pre.endswith('->'):
            return LINKS[file]
        if word in ('_Getptr','_Release','empty','_Make') and re.search(r'(?:_Self|_Handle|node_type)(?:\.|::)$',pre):
            return '_Node_handle'
    if file=='algorithm' and word=='invoke' and pre.endswith('_STD') and '_STL_' in context:
        return 'std'
    if file=='algorithm':
        if word=='empty' and pre.endswith('_Match.') and re.search(r'\b_Match\s*=\s*_RANGES\s+search\(',context):
            return 'subrange'
        if word=='value' and pre.endswith(').') and re.search(r'\b_RANGES\s+fold_left_first_with_iter\(',pre):
            return 'in_value_result'
    if file=='iterator' and word=='base' and 'counted_iterator' in scope and re.search(
            r'\bmove\(_It\)\.$',pre) and re.search(r'counted_iterator<\w+>&&\s+_It\b',context):
        return 'counted_iterator'
    if file=='type_traits' and word=='type' and re.search(r':\s*_Maximum<.*>::$',pre):
        return 'integral_constant'
    if file in CHRONO.split()+['thread','semaphore']:
        if re.search(r'_Clock::$',pre):
            return TIME_CLOCKS
        if word=='period' and '_Duration::' in pre:return 'duration'
        if word=='rep' and 'duration' in context.lower():return 'duration'
        if word=='count' and pre.endswith('.') and re.search(r'duration|_Rel_time|_CT\(|_Leap_sec|_CommonType|_Subseconds\.',context):
            return 'duration'
        if word=='den' and '_Period' in pre:return 'ratio'
        if '_TimeZonePtr' in pre and pre.endswith('->'):return 'time_zone'
        if re.search(r'_(Source|Dest)Clock::$',pre):
            return 'utc_clock' if word.endswith('_sys') else '_File_time_clock gps_clock tai_clock'
        if word in ('result','first') and pre.endswith('_Val.'):return 'local_info'
        if word in ('abbrev','offset') and pre.endswith('.first.'):return 'sys_info'
        if word.startswith('_On_') and pre.endswith('_At.'):return '_Chrono_specs_setter'
        if pre.endswith('_Ctype_fac.'):return 'ctype'
    if file=='mdspan':
        if word in ('extent','rank_dynamic','rank') and re.search(r'_Exts\.|[Ee]xtents(?:_type)?::',pre):
            return 'extents'
        if re.search(r'_(?:Mp|StridedLayoutMapping|OtherMapping)::$',pre):return 'mapping'
        if pre.endswith('accessor_type::'):return 'default_accessor'
        if pre.endswith('_OtherLayoutPolicy::template'):return 'layout_left layout_right layout_stride'
    if file in ('__msvc_ostream.hpp','xstring','__msvc_string_view.hpp','regex'):
        if re.search(r'_(?:Char_traits|Traits)::$',pre) and word in ('lt','eof','eq_int_type','assign','length','comparison_category'):
            return CHAR_TRAITS
        if file=='regex' and word in ('translate','char_type'):return '_Regex_traits'
    if file=='format' and pre.endswith('_At.') and (word.startswith('_On_') or word=='_Parse_context'):
        return INTERNAL_FORMAT
    if file in ('format','__msvc_ranges_tuple_formatter.hpp'):
        if word=='iterator':
            if '__pc' in pre:return 'basic_format_parse_context'
            if '_Context::' in pre or '_FormatContext::' in pre:return 'basic_format_context'
        if pre.endswith('iterator::') and word=='container_type':return 'back_insert_iterator'
        if pre.endswith('_Traits::') and word=='_Count':return '_Fmt_buffer_traits'
    if file in ('type_traits','functional','xtr1common','utility','variant','future'):
        if word=='_Copy' and pre.endswith('_Old_fn_impl->') and '_Function_base' in scope:
            # function::_Getimpl() returns _Ptrt*, the virtual interface.
            return '_Func_base'
        if word=='value' and pre.endswith('::') and re.search(
            r'_First|_Next|_Trait|_Is_|_Maximum|_Find_|_Invoke|_Variant|tuple_size|invocable|is_same|_Fty',context):
            return 'integral_constant'
        if word=='_Class_type':
            return '_Is_memfunptr' if '_Is_memfunptr' in pre else '_Is_member_object_pointer'
        if word.startswith('_Is_') and '_invoke_traits' in context.lower():return INVOKE
        if word=='type' and '_Get_function_impl' in pre:return '_Get_function_impl'
        if word=='_Call' and '_Invoker1' in pre:
            return '_Invoker_functor _Invoker_pmd_object _Invoker_pmd_pointer _Invoker_pmd_refwrap ' \
                   '_Invoker_pmf_object _Invoker_pmf_pointer _Invoker_pmf_refwrap'
        if pre.endswith('_RefWrap::') or word=='get' and re.search(r'_(?:Rw|Arg1|Tid)\.$',pre):
            return 'reference_wrapper'
        if word=='_Guide_type' and '_Is_memfunptr' in pre:return '_Is_memfunptr'
        if pre.endswith('this->') and word in ('_Reset_alloc','_Target'):return '_Func_class'
        if word=='_Construct_with_fn' and pre.endswith('this->template'):return '_Function_base'
        if word=='_Get_fn' and pre.endswith('.'):return '_Packaged_state'
    if file=='variant':
        if word=='_Size' and '_Storage' in pre:return '_Variant_storage_'
        if word in ('_Idx','_Val') and '_Ref' in pre:return '_Tagged'
        if word=='_Storage' and pre.endswith('.'):return '_Variant_base'
        if word=='_Dispatch2' and pre.endswith('::template'):return '_Variant_dispatcher'
        if word=='type' and 'variant_size<' in pre:return 'integral_constant'
    if file=='execution':
        if '_Static_partitioned_find_end_forward2 _Operation' in context:
            if pre.endswith('_Operation._Basis.'):return '_Static_partition_range'
            if pre.endswith('_Operation._Results.'):return '_Parallel_choose_max_result _Parallel_choose_max_chunk'
        if word in ('_Ivdep','_Parallelize') and '_ExPo' in pre:
            return 'sequenced_policy parallel_policy parallel_unsequenced_policy unsequenced_policy'
        if re.search(r'(_Intermediate_result|_Vec)\.$',pre):return 'vector'
    if file=='numeric' and '_Floating_type_traits' in pre:return '_Floating_type_traits'
    if file in ('flat_map','flat_set','vector'):
        if word in ('keys','values') and pre.endswith('->'):return 'containers'
        if re.search(r'(?:_Data(?:\.keys|\.values)?\.|_(?:Target1|Target2)->(?:(?:keys|values)\.)?|(?:key_|mapped_)?container_type::|_KeyContainer::)$',pre):
            return SEQUENCE
        if word=='_Verify_offset' and pre.endswith('_it.'):return '_Vector_const_iterator _Deque_const_iterator'
    if file=='deque' and pre.endswith('_Mydeque::'):return '_Deque_val'
    if file in ('ppltasks.h','pplcancellation_token.h'):
        if pre.endswith('_PTask->'):return 'task'
        if pre.endswith('_GetImpl()->') or pre.endswith('_ThenGetImpl()->'):return '_Task_impl_base'
        if word=='register_callback' and pre.endswith('_It->'):return 'cancellation_token'
        if word in ('_JoinAllTokens_Add','_WhenAnyContinuationWrapper') and post.startswith('('):return 'details'
        if word=='result_type' and pre.endswith('value_type::'):return 'task'
    if file=='__msvc_ranges_to.hpp' and word=='_Fun' and pre.endswith('_Parent->'):return 'transform_view'
    if file=='__msvc_formatter.hpp' and word in ('key_type','mapped_type') and pre.endswith('_Rng::'):
        return 'map multimap unordered_map unordered_multimap flat_map flat_multimap _Flat_map_base'
    if file=='__msvc_iter_core.hpp':
        if 'indirectly_readable_traits<' in pre:return '_Cond_value_type'
        if 'incrementable_traits<' in pre:return 'incrementable_traits'
    if file in ('ranges','iterator','xutility','filesystem'):
        if word in ('_Verify_offset','_Unwrapped','_Seek_to') and pre.endswith('.'):
            if file=='filesystem':return None
            if '_Last' in pre and '_Sentinel' in scope:return None
            return ITERATORS
        if word=='_Get_current' and 'move_iterator' in scope:return 'move_iterator'
        if file=='ranges':
            if word=='_Current' and 'lazy_split_view' in scope and '_Outer_iter' in scope and re.search(
                    r'\b(?:_Left|_Right|_Other)\.$',pre):
                return '_Outer_iter_base'
            if word in ('char_type','traits_type') and pre.endswith('_Stream::'):return 'basic_istream basic_ios'
            if word=='_Div_ceil' and post.startswith('('):return 'ranges'
            if word=='_Current' and any(w in scope for w in ('lazy_split_view','zip_transform_view','adjacent_transform_view')):
                return '_Outer_iter _Iterator'
            if word=='_Outer' and 'join_view' in scope:return '_Iterator_base'
            if word=='_Function' and 'zip_transform_view' in scope:return 'zip_transform_view'
            if word=='_Get_last_element' and pre.endswith('.'):return '_Iter_base'
            if word in ('begin','end') and ('subrange' in context or '_Rng' in pre and 'reverse_iterator' in context):return 'subrange'
            if word=='base' and pre.endswith(('.end().','.begin().')):return 'reverse_iterator'
            if word=='base' and ('_Can_extract_base' in context or '_Rng' in pre or '_Range' in pre) and 'ref_view' not in context:return 'reverse_view'
            if word=='base' and '_After_prev' in pre:return 'reverse_iterator'
            if word=='base' and 'ref_view' in context:return 'ref_view'
            if word=='_Current' and '_Iterator' in scope:return '_Iterator'
    if file=='mutex' and word in ('lock','unlock','try_lock') and '_Lk' in pre:
        return '_Mutex_base mutex recursive_mutex timed_mutex recursive_timed_mutex shared_mutex shared_timed_mutex'
    if file in ('ios','locale','xlocale'):
        if word=='_Get_index' and pre.endswith('::id.'):return 'id'
        if word=='narrow' and '_Ctype' in pre:return 'ctype'
        if word=='compare' and '_Coll_fac' in pre:return 'collate'
    if file=='scoped_allocator' and word=='outer_allocator':return 'scoped_allocator_adaptor'
    if file=='memory' and word=='_Esft_type':return 'enable_shared_from_this'
    if file=='random' and word=='generate' and pre.endswith('_Seq.'):return 'seed_seq'
    if file=='xsmf_control.h' and word=='_Construct_from':return '_Optional_construct_base _Variant_base'

def arity(post):
    if not post.startswith('('):return
    stack=[]
    commas=0
    for pos,c in enumerate(post[1:],1):
        if c in ('"',"'"):return
        if c in '({[<':stack.append(c)
        elif c==')' and not stack:return commas+int(bool(post[1:pos].strip()))
        elif c in ')}]>':
            if not stack or '({[<'.index(stack.pop())!=')}]>'.index(c):return
        elif not stack and c==',':commas+=1


def candidates(path,lines,line,col,word,revision):
    if not INDEX.is_file() or not PCH.is_file() or PCH.stat().st_mtime_ns!=revision:return ()
    paths,scopes,records=inventory(INDEX.stat().st_mtime_ns,revision)
    if path not in paths or word not in records:return ()
    n=paths[path]
    entries=records[word]
    if any(f==n and l==line and c==len(lines[line-1][:col].encode())+1 for f,l,c,*_ in entries):return ()
    scope=max((s for lo,hi,s in scopes.get(str(n),()) if lo<=line<=hi),key=len,default=[])
    pre=lines[line-1][:col].rstrip()
    post=lines[line-1][col+len(word):].lstrip()
    context='\n'.join(lines[max(0,line-6):line])
    # SAL lock annotations can disappear entirely during preprocessing.
    # Only resolve an unqualified field of the enclosing class.
    if scope and re.search(r'\b_(?:Guarded_by|Write_guarded_by)_\(\s*$',pre) and post.startswith(')'):
        local={(path,l,c) for f,l,c,t,k,_ in entries if f==n and k=='FIELD_DECL' and t==scope}
        if len(local)==1:return list(local)
    # A traits primary may be incomplete while a partial specialization
    # supplies its sole nested alias. Require a visible record and a unique
    # alias in this header, including the record's namespace chain.
    owners=match(path.name,word,pre,post,scope,context)
    qualifier=not owners and re.search(r'\btypename\s+(\w+)\s*<[^<>;]+>\s*::$',pre)
    if qualifier:
        owner=qualifier[1]
        classes={tuple(t)+(owner,) for f,l,c,t,k,_ in records.get(owner,())
                 if f==n and l<line and k=='CLASS_TEMPLATE_PARTIAL_SPECIALIZATION'}
        aliases={(path,l,c) for f,l,c,t,k,_ in entries if f==n and l<line and
                 k in ('TYPE_ALIAS_DECL','TYPEDEF_DECL') and tuple(t) in classes}
        if len(classes)==len(aliases)==1:return list(aliases)
    if scope and scope[-1]==word and re.fullmatch(r'(?:\s*(?:explicit|constexpr|consteval|inline|virtual|_CONSTEXPR\w*|~))*',pre) and post.startswith('('):
        hits=[(f,l,c) for f,l,c,t,k,*_ in entries if k in TYPES and t==scope[:-1] and f==n and l<line]
        if hits:
            _,l,c=max(hits,key=lambda h:h[1])
            return [(path,l,c)]
    if owners=='allocator polymorphic_allocator scoped_allocator_adaptor' and '_Default_allocator_traits' in scope:
        owners='allocator'
    if not owners:return ()
    family=set(owners.split())
    count=arity(post)
    if count is None and post.startswith('('):
        count=arity(post+' '.join(lines[line:line+3]))
    hits=[]
    for f,l,c,t,k,args in entries:
        # The libclang cursor chain of an alias template includes the
        # alias itself. Match the enclosing record, not the repeated name.
        if k=='TYPE_ALIAS_DECL' and t and t[-1]==word and pre.endswith('::template'):
            t=t[:-1]
        if not t or t[-1] not in family or k in TYPES and word!='mapping':continue
        if args and count is not None and not args[0]<=count<=args[1]:continue
        if args and owners==SEQUENCE and word in ('begin','end') and bool(args[2])!=('const_reverse_iterator' in pre):continue
        hits.append((f,l,c,t))
    if owners in ('_Iterator','_Sentinel'):
        hits=[hit for hit in hits if hit[0]==n and len(scope)>2 and scope[2] in hit[3]]
    if owners=='_Deque_val':hits=[h for h in hits if h[0]==n]
    if owners=='_Outer_iter _Iterator':
        receivers={'lazy_split_view','zip_view','adjacent_view'}
        hits=[h for h in hits if h[0]==n and any(s in h[3] and
              (s in scope or s.replace('_view','_transform_view') in scope) for s in receivers)]
    files=list(paths)
    if word=='_Parse_context' and pre.endswith('_At.'):
        # The format-string handler must implement all three callbacks.
        for required in ('_On_text','_On_replacement_field','_On_format_specs'):
            implemented=[item[3] for item in records.get(required,())]
            hits=[h for h in hits if h[3] in implemented]
    result=set()
    for f,l,c,t in hits:
        if f==n and l==line:continue
        if f==n and owners=='counted_iterator' and word=='base' and '&&' not in lines[l-1].partition('base()')[2]:
            continue
        if f==n and word=='_Get_current' and owners=='move_iterator':
            # The explicit move selects the rvalue-qualified accessor.
            sig=lines[l-1]
            if 'move(' in pre and '&&' not in sig.partition('()')[2]:continue
        result.add((files[f],l,c))
    return sorted(result)


@lru_cache(maxsize=8)
def bit_storage(content):
    return (bool(re.search(r'\busing\s+_Vbase\s*=\s*unsigned int\s*;',content))
            and bool(re.search(r'\busing\s+_Vectype\s*=\s*vector<\s*_Vbase\s*,',content))
            and bool(re.search(r'\b_Vectype\s+_Myvec\s*;',content)))


def refine(unit,start,word,hits,read):
    """Narrow a complete family only when the source identifies a specific receiver."""
    if not hits or len(hits)<2:return hits
    path=Path(unit.path)
    prefix=unit.tree.text[max(start-1250,0):start]
    after=unit.tree.text[start+len(word):start+len(word)+64]
    chosen=[]
    for h in hits:
        p=Path(h['path'])
        line=h['range']['start']['line']
        if path.name=='vector' and p==path and prefix.endswith('_Myvec.') and bit_storage(unit.tree.text):
            if word not in ('_Unchecked_begin','_Unchecked_end','size','capacity','empty'):return hits
            # vector<bool> stores an ordinary vector<unsigned int>. Only
            # the primary's methods apply to its _Myvec receiver.
            position=unit.tree.text.find('using _Vbase')
            if position<0:return hits
            if line<unit.tree.text.count('\n',0,position):chosen.append(h)
        elif word=='move' and p.name=='ios' and prefix.endswith('_Myios::') and re.match(r'\(\s*_STD\s+move\s*\(',after):
            if re.search(r'\bmove\s*\(\s*basic_ios\s*&&',read(p)[line]):chosen.append(h)
        elif word in ('get','release') and p.name=='memory' and prefix.endswith('_Decay_copied.') and re.search(
                r'\bauto\s+_Decay_copied\s*=\s*_STD\s+make_unique<_Tuple>\(',prefix):
            # This make_unique constructs a tuple, not an array.
            header='\n'.join(read(p)[:line])
            if header.rfind('class unique_ptr ')>header.rfind('class unique_ptr<'):chosen.append(h)
        elif word=='_Get_scary' and p.name=='xtree' and prefix.endswith('_Mybase::') and path.name=='map' and (
                '_Insert_or_assign' in prefix or '_Try_emplace' in prefix):
            if not re.search(r'\)\s+const\b',read(p)[line]):chosen.append(h)
        else:
            return hits
    return chosen if len(chosen)==1 else hits
