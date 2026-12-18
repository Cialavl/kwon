"""Enumerate Clang reference events including uses emitted by implicit instantiation."""
import ctypes

from cpp_clang_api import runtime


def visit(tu,callback,*,resolved_only=False):
    _,ci,index = runtime()

    class Entity(ctypes.Structure):
        _fields_ = [('kind',ctypes.c_int),('template',ctypes.c_int),('language',ctypes.c_int),
                    ('name',ctypes.c_char_p),('usr',ctypes.c_char_p),('cursor',ci.Cursor)]

    class Reference(ctypes.Structure):
        _fields_ = [('kind',ctypes.c_int),('cursor',ci.Cursor),('loc',ci.SourceLocation),
                    ('entity',ctypes.POINTER(Entity)),('parent',ctypes.POINTER(Entity)),
                    ('container',ctypes.POINTER(ci.Cursor))]

    lib = ci.conf.lib
    lib.clang_IndexAction_create.restype = ctypes.c_void_p
    lib.clang_indexLoc_getCXSourceLocation.restype = ci.SourceLocation
    lib.clang_indexLoc_getCXSourceLocation.argtypes = [ci.SourceLocation]
    action = ctypes.c_void_p(lib.clang_IndexAction_create(index))
    errors = []

    @ctypes.CFUNCTYPE(None,ctypes.c_void_p,ctypes.POINTER(Reference))
    def reference(user,ptr):
        if errors:
            return
        try:
            r = ptr.contents
            if not r.entity:
                return
            entity = r.entity.contents
            if not entity.name:
                return
            word = entity.name.decode('utf-8','replace')
            if not word.isidentifier():
                return
            loc = lib.clang_indexLoc_getCXSourceLocation(r.loc)
            if loc.file:
                if resolved_only and r.cursor._kind_id==ci.CursorKind.DECL_REF_EXPR.value:
                    # For a dependent call the primary template emits one
                    # event per unselected overload. Only the instantiated
                    # expressions bind to an actual function declaration.
                    use = r.cursor
                    use._tu = tu
                    decl = use.referenced
                    if decl and decl._kind_id==ci.CursorKind.OVERLOADED_DECL_REF.value:
                        return
                cur = entity.cursor
                cur._tu = tu
                callback(loc,word,cur)
        except Exception as exc:
            errors.append(exc)

    callbacks = (ctypes.c_void_p*8)()
    callbacks[7] = ctypes.cast(reference,ctypes.c_void_p)
    try:
        status = lib.clang_indexTranslationUnit(action,None,ctypes.byref(callbacks),
                                                ctypes.sizeof(callbacks),2|4,tu)
        if errors:
            raise errors[0]
        if status:
            raise RuntimeError('Clang indexing failed '+str(status))
    finally:
        lib.clang_IndexAction_dispose(action)
