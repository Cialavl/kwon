"""Whole-unit audit of physical uses hidden inside expanded SDK macros."""
from collections import defaultdict
import ctypes
from pathlib import Path
import time

from stl_reference import runtime,source,OUT,FLAGS,word_at,save,targets,kind
from stl_clangd import frozen,ROOT


def main():
    _,ci,index = runtime()
    code = source()
    main = str(OUT/'debug-all.cpp')
    args = [*FLAGS,'-UNDEBUG','-D_DEBUG','-D_ENABLE_STL_INTERNAL_CHECK=1','-D_ANNOTATE_STL']
    tu = index.parse(main,args=args,unsaved_files=[(main,code)],options=1)
    errors = [str(d) for d in tu.diagnostics if d.severity>=ci.Diagnostic.Error]
    if errors:
        raise RuntimeError(errors[:5])
    sites = {(p,l,c,w) for p,items in frozen().items() for l,c,w,*_ in items}
    words = {w for p,l,c,w in sites}
    data = defaultdict(set)
    lib = ci.conf.lib
    ids = {getattr(ci.CursorKind,k).value for k in (
        'TYPE_REF','TEMPLATE_REF','MEMBER_REF','MEMBER_REF_EXPR','NAMESPACE_REF','DECL_REF_EXPR','VARIABLE_REF')}
    start = time.monotonic()
    file = ci.c_object_p()
    line,col = ctypes.c_uint(),ctypes.c_uint()
    for node in tu.cursor.walk_preorder():
        if node._kind_id not in ids:
            continue
        w = node.spelling
        if w not in words:
            continue
        lib.clang_getSpellingLocation(node.location,ctypes.byref(file),ctypes.byref(line),ctypes.byref(col),None)
        if not file:
            continue
        p = Path(str(ci.File(file)))
        if not p.is_file():
            continue
        word,c = word_at(p,line.value,col.value)
        key = p,line.value-1,c,w
        if word!=w or key not in sites:
            continue
        ref = node.referenced
        if ref and ref.spelling==w:
            for point,_ in targets(ref,w):
                if point!=key[:3]:
                    data[key].add(point)
    save(ROOT/'spelling.json',[[str(p),l,c,w,[[str(j),i,b] for j,i,b in sorted(v)]]
                                for (p,l,c,w),v in sorted(data.items())])
    print(len(data),'bindings',round(time.monotonic()-start,2),'seconds')


if __name__=='__main__':
    main()
