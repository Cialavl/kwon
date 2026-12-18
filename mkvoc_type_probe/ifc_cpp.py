"""Small, fail-closed reader of the C++ subset in a set of IFC 0.44 files.
No C++ source, object symbols, prior query engine or project-specific names.
"""
from dataclasses import dataclass
from functools import cache
from pathlib import Path
import sys
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mkui_type_probe'))
from ifc_reader import Interface


class Unsupported(Exception):
    pass


class Invalid(Exception):
    pass


def check(test, why):
    if not test:
        raise Unsupported(why)


def single(values, why):
    values = list(values)
    check(len(values) == 1, (why, len(values)))
    return values[0]


@dataclass(frozen=True, slots=True)
class T:
    head: tuple | str
    args: tuple = ()


@dataclass(frozen=True, slots=True)
class Record:
    ty: T
    data: bytes


class Word(str):
    ref = None


PUNCT = {1:'(', 2:')', 3:'[', 4:']', 5:'{', 6:'}', 7:':', 8:'?', 9:';', 10:'::'}
OP = {1:'=', 2:',', 3:'!', 5:'-', 6:'*', 10:'>>', 14:'&', 15:'++', 17:'<', 19:'>',
      21:'==', 22:'!=', 34:'&&', 36:'...', 37:'.', 38:'->'}
KW = {4:'auto', 5:'bool', 9:'char', 13:'class', 15:'const', 16:'consteval',
      17:'constexpr', 24:'decltype', 30:'else', 35:'false', 37:'for', 41:'if',
      50:'operator', 57:'requires', 59:'return', 62:'sizeof', 63:'static',
      64:'static_assert', 68:'template', 72:'true', 79:'using', 81:'void'}
DECL = {2:'variable', 3:'parameter', 4:'field', 6:'scope', 7:'enum', 8:'alias', 10:'template',
        11:'partial-specialization', 14:'concept', 15:'function', 16:'method', 27:'tuple'}


class Reader:
    def __init__(self, folder, modules=None):
        self.units = {p.stem:Interface(p) for p in folder.glob('*.ifc')
                      if modules is None or p.stem in modules}

    @cache
    def ref(self, mod, key):
        f = self.units[mod]
        if key & 31 == 20:
            a, b, target = f.row('decl.reference', key >> 5)
            return self.ref(f.string(a) + ('-' + f.string(b) if b else ''), target)
        return mod, key

    def rows(self, mod, table):
        f = self.units[mod]
        for i in range(f.count(table)):
            yield i, f.row(table, i)

    @cache
    def row(self, ref):
        mod, key = ref
        return self.units[mod].row('decl.' + DECL[key & 31], key >> 5)

    def choices(self, ref):
        m, d = ref
        if d & 31 == 27:
            start, n = self.row(ref)
            return [self.ref(m, self.units[m].row('heap.decl',j)[0]) for j in range(start,start+n)]
        return [ref]

    @cache
    def name(self, ref, qualified=False):
        mod, key = ref
        tag = key & 31
        if tag == 27:
            return self.name(self.choices(ref)[0], qualified)
        if tag not in DECL:
            return '?decl'+str(tag)
        f = self.units[mod]
        a = self.row(ref)
        name = f.string(a[0]) if tag in (3,4,7,8,14) else f.name(a[0])
        outer = {6:6, 7:7, 8:4, 10:3, 14:3, 15:4, 16:4}.get(tag)
        if qualified and outer and a[outer]:
            name = self.name(self.ref(mod,a[outer]),True) + '::' + (name or '?')
        return name or '?'

    def pretty(self, t):
        if isinstance(t, Record):
            return json.dumps(t.data.rstrip(b'\0').decode(),ensure_ascii=False)
        if not isinstance(t,T):
            return str(t)
        if t.head in ('&','*','...'):
            return self.pretty(t.args[0]) + t.head
        name = self.name(t.head,True) if isinstance(t.head,tuple) else t.head
        return name + ('<' + ','.join(map(self.pretty,t.args)) + '>' if t.args or name=='std::tuple' else '')

    def location(self, ref):
        return self.units[ref[0]].location(self.row(ref))

    def expr_ref(self, m, e):
        check(e & 63 == 5, ('expected decl expression',m,e))
        return self.ref(m,self.units[m].row('expr.decl',e >> 6)[3])

    def literal(self, m, e):
        check(e & 63 == 2, ('literal',m,e))
        v = self.units[m].row('expr.literal', e >> 6)[3]
        check(not v & 3, 'external literal')
        return v >> 2

    @cache
    def sentence(self, mod, number):
        f = self.units[mod]
        check(number > 0, 'absent sentence')
        start, n, *_ = f.row('src.sentence',number-1)
        result = []
        for i in range(start,start+n):
            _,_,value,k = f.row('src.word',i)
            cat, code = k >> 16, k & 65535
            if k in (0x12000,0x12001,0x22000,0x22001):
                continue
            ref = None
            if k == 0x60000:
                spelling = f.string(value)
            elif k == 0x32002 and value & 63 == 5:
                ref = self.expr_ref(mod,value)
                spelling = self.name(ref)
            elif k == 0x30001 and value & 63 == 2 and not f.row('expr.literal',value >> 6)[3] & 3:
                spelling = str(self.literal(mod,value))
            elif k == 0x30002:
                spelling = '"..."'
            else:
                spelling = {2:PUNCT,4:OP,5:KW}.get(cat,{}).get(code, f'#{k:x}')
            token = Word(spelling)
            token.ref = ref
            result.append(token)
        return tuple(result)

    def words(self, ref, index=7):
        return self.sentence(ref[0],self.row(ref)[index])

    def unpack(self, m, e):
        f = self.units[m]
        if e & 63 == 51:
            start,n = f.row('expr.tuple',e >> 6)[3:]
            for pos in range(start,start+n):
                yield f.row('heap.expr',pos)[0]
        elif e & 63 == 58:
            yield from self.unpack(m,f.row('expr.packed-template-arguments',e >> 6)[3])
        elif e:
            yield e

    def args(self,m,e):
        out = []
        for x in self.unpack(m,e):
            for y in self.unpack(m,x) if x & 63 == 58 else (x,):
                out.append(self.expr(m,y))
        return tuple(out)

    @cache
    def expr(self,m,e):
        f = self.units[m]
        tag,i = e & 63,e >> 6
        if tag == 2:
            return self.literal(m,e)
        if tag == 4:
            return self.ty(m,f.row('expr.type',i)[3])
        if tag == 5:
            return T(self.expr_ref(m,e))
        if tag == 7:
            ident,args = f.row('expr.template-id',i)[3:]
            if ident & 63 == 5:
                return T(self.expr_ref(m,ident),self.args(m,args))
        if tag == 13:
            return self.expr(m,f.row('expr.read',i)[3])
        if tag == 12:
            base,member = f.row('expr.path',i)[3:]
            check(member & 63 == 8,'qualified type')
            name = f.row('expr.unqualified-id',member >> 6)[3]
            args = ()
            if name & 7 == 5:
                name,values = f.row('name.specialization',name >> 3)
                args = self.args(m,values)
            return T('typename',(self.expr(m,base),f.name(name),*args))
        if tag == 42:
            prod = f.row('expr.product-type-value',i)
            if prod[4] & 63 == 45 and not prod[5]:
                array = f.row('expr.array-value',prod[4] >> 6)
                data = bytes(self.literal(m,v)&255 for v in self.unpack(m,array[3]))
                return Record(self.ty(m,prod[3]),data)
        return T(f'?expr{tag}@{m}:{i}')

    @cache
    def ty(self,m,t):
        f = self.units[m]
        tag,i = t & 31,t >> 5
        if tag == 1:
            v, = f.row('type.fundamental',i)
            return T({0:'void',1:'bool',2:'char',4:'int',5:'float',18:'empty-pack',
                      0x20604:'unsigned long long'}.get(v,'?fund'+str(v)))
        if tag == 2:
            return T(self.ref(m,f.row('type.designated',i)[0]))
        if tag in (4,13):
            return self.expr(m,f.row('type.syntactic' if tag==4 else 'type.typename',i)[0])
        if tag in (5,6,8,9,14):
            table,ctor = {5:('expansion','...'),6:('pointer','*'),8:('lvalue-reference','&'),
                          9:('rvalue-reference','&&'),14:('qualified','const')}[tag]
            return T(ctor,(self.ty(m,f.row('type.'+table,i)[0]),))
        if tag == 17:
            _,which,known = f.row('type.placeholder',i)
            return self.ty(m,known) if known else T({21:'auto',22:'decltype(auto)'}[which])
        if tag == 10:
            fn = f.row('type.function',i)
            if not any(fn[1:]):
                return T(self.pretty(self.ty(m,fn[0]))+'()')
        return T(f'?type{tag}@{m}:{i}')

    def chart(self,m,idx):
        if idx:
            check(idx & 3 == 1,'multilevel chart')
            start,n,_ = self.units[m].row('chart.unilevel',idx >> 2)
            for j in range(start,start+n):
                yield self.ref(m,j << 5 | 3)

    @cache
    def formals(self,ref):
        return tuple(self.chart(ref[0],self.row(ref)[4]))

    def pack(self,param):
        return self.row(param)[3] & 31 == 5

    def externally_visible(self,ref):
        # IFC 0.44 Access is a byte, in three different record layouts.
        # 0 means unspecified, 1 private, 2 protected, 3 public.
        tag = ref[1]&31
        row = self.row(ref)
        if tag==4:
            access = row[7]>>16
        elif tag==16:
            access = row[6]>>24
        elif tag==10:
            access = row[10]>>8
        else:
            return True
        return (access & 255) not in (1,2)

    @cache
    def member_index(self,mod,tag):
        result = {}
        for i,r in self.rows(mod,'decl.'+DECL[tag]):
            parent = r[3 if tag==10 else 4]
            result.setdefault(parent,[]).append(self.ref(mod,i<<5 | tag))
        return result

    def members(self,ref,tag,name=None):
        m,d = ref
        for candidate in self.member_index(m,tag).get(d,()):
            if name is None or self.name(candidate)==name:
                yield candidate

    def field(self,m,owner,name):
        f = self.units[m]
        i = single((i for i,r in self.rows(m,'decl.scope') if f.name(r[0])==owner),owner)
        ref = single(self.members((m,i<<5|6),4,name),name)
        return self.ty(m,self.row(ref)[3])
