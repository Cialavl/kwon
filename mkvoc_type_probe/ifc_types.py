"""A deliberately partial MSVC IFC 0.44 decoder for the captured x64 modules."""
from dataclasses import dataclass
from functools import cache
import json
import sys
from pathlib import Path

HOME = Path(__file__).resolve().parents[1]
BASE = HOME / 'build' / 'mkvoc_type_probe'
sys.path.insert(0, str(HOME / 'mkui_type_probe'))
from ifc_reader import Interface


@dataclass(frozen=True, slots=True)
class Type:
    name: str
    args: tuple = ()
    origin: tuple = ()  # (partition filename stem, encoded DeclIndex)

    def text(self):
        if self.name == 'Mk::wg2::detail::ResourceBases' and self.args == (Type('void'),):
            return 'std::tuple<>'
        if self.name == 'function()':
            return self.args[0].text() + '()'
        return self.name + ('<' + ','.join(a.text() for a in self.args) + '>' if self.args else '')

    def substitute(self, bindings):
        if self.origin in bindings:
            return bindings[self.origin]
        return Type(self.name, tuple(a.substitute(bindings) for a in self.args), self.origin)


def only(items):
    value, = items
    return value


def indices(f, table):
    for i in range(f.count(table)):
        yield i, f.row(table, i)


class Graph:
    def __init__(self, directory):
        self.units = {file.stem: Interface(file) for file in sorted(directory.glob('*.ifc'))}
        self.touched = set()

    @cache
    def declaration(self, mod, key):
        self.touched.add(mod)
        f = self.units[mod]
        tag, i = key & 31, key >> 5
        if tag == 20:
            module, partition, target = f.row('decl.reference', i)
            name = f.string(module) + ('-' + f.string(partition) if partition else '')
            return self.declaration(name, target)
        table = {3: 'parameter', 6: 'scope', 8: 'alias', 10: 'template'}.get(tag)
        if not table:
            return Type(f'?decl{tag}', origin=(mod, key))
        row = f.row('decl.' + table, i)
        name = f.string(row[0]) if tag in (3, 8) else f.name(row[0])
        parent = {3: 0, 6: row[6], 8: row[4], 10: row[3]}[tag]
        if parent:
            name = self.declaration(mod, parent).name + '::' + (name or '?anonymous')
        return Type(name or '?anonymous', origin=(mod, key))

    def find(self, mod, kind, name, owner):
        f = self.units[mod]
        for i, row in indices(f, 'decl.' + kind):
            ident = f.string(row[0]) if kind in ('field', 'alias') else f.name(row[0])
            if ident == name and self.declaration(mod, row[4]).name == owner:
                yield i, row

    def entry(self, mod, kind, name, owner):
        i, row = only(self.find(mod, kind, name, owner))
        idx = row[5 if kind == 'alias' else 3]
        return self.type(mod, idx), dict(module=mod, table='decl.' + kind, row=i,
                                       owner=owner, name=name, type_index=hex(idx),
                                       location=self.units[mod].location(row))

    @staticmethod
    def unpack(f, expr):
        tag, i = expr & 63, expr >> 6
        if tag == 51:
            start, count = f.row('expr.tuple', i)[3:]
            for pos in range(start, start + count):
                yield f.row('heap.expr', pos)[0]
        elif tag == 58:
            yield from Graph.unpack(f, f.row('expr.packed-template-arguments', i)[3])
        elif expr:
            yield expr

    @staticmethod
    def number(f, expr):
        if expr & 63 != 2:
            raise ValueError('expected literal')
        value = f.row('expr.literal', expr >> 6)[3]
        if value & 3:
            raise ValueError('expected immediate integer')
        return value >> 2

    @cache
    def argument(self, mod, expr):
        f = self.units[mod]
        tag, i = expr & 63, expr >> 6
        if tag == 4:
            return self.type(mod, f.row('expr.type', i)[3])
        if tag == 42:
            prod = f.row('expr.product-type-value', i)
            arr = prod[4]
            if arr & 63 != 45 or prod[5]:
                return Type('?product')
            array = f.row('expr.array-value', arr >> 6)
            data = bytes(self.number(f, x) & 255 for x in self.unpack(f, array[3]))
            if not data.endswith(b'\0'):
                return Type('?array')
            # Only treat the observed FixedString char[N] representation as an id.
            kind = self.type(mod, prod[3])
            if kind.name != 'Mk::wg2::FixedString' or kind.args[0].name != str(len(data)):
                return Type('?product')
            return Type(json.dumps(data[:-1].decode(), ensure_ascii=False))
        if tag == 2:
            return Type(str(self.number(f, expr)))
        return Type(f'?expr{tag}')

    @cache
    def type(self, mod, key):
        self.touched.add(mod)
        f = self.units[mod]
        tag, i = key & 31, key >> 5
        if tag == 1:
            val, = f.row('type.fundamental', i)
            return Type({0:'void', 1:'bool', 2:'char', 4:'int', 5:'float'}.get(val, f'?fund{val}'))
        if tag == 2:
            return self.declaration(mod, f.row('type.designated', i)[0])
        if tag == 10:
            fn = f.row('type.function', i)
            if fn[1:] == (0, 0, 0, 0):
                return Type('function()', (self.type(mod, fn[0]),))
        if tag != 4:
            return Type(f'?type{tag}')
        expr, = f.row('type.syntactic', i)
        if expr & 63 != 7:
            return Type(f'?syntax{expr & 63}')
        ident, args = f.row('expr.template-id', expr >> 6)[3:]
        if ident & 63 != 5:
            return Type(f'?name{ident & 63}')
        base = self.declaration(mod, f.row('expr.decl', ident >> 6)[3])
        params = []
        for arg in self.unpack(f, args):
            for value in self.unpack(f, arg) if arg & 63 == 58 else (arg,):
                params.append(self.argument(mod, value))
        return Type(base.name, tuple(params), base.origin)

    def direct_members(self, cls):
        if not cls.origin:
            return {}
        mod, key = cls.origin
        f = self.units[mod]
        if key & 31 == 10:
            key = f.row('decl.template', key >> 5)[5]
        if key & 31 != 6:
            return {}
        scope = f.row('decl.scope', key >> 5)
        if not scope[5]:
            return {}
        start, count = f.row('scope.desc', scope[5] - 1)
        result = {}
        for pos in range(start, start + count):
            ref, = f.row('scope.member', pos)
            kind = {4:'field', 16:'method', 2:'variable'}.get(ref & 31)
            if not kind:
                continue
            row = f.row('decl.' + kind, ref >> 5)
            name = f.string(row[0]) if kind == 'field' else f.name(row[0])
            if name:
                result[name] = dict(kind=kind, location=f.location(row), type_index=hex(row[3]))
        return result

    def poll(self, obj):
        """Only the observed one-parameter class template with a unique poll method."""
        mod, key = obj.origin
        f = self.units[mod]
        template = f.row('decl.template', key >> 5)
        chart = template[4]
        if key & 31 != 10 or chart & 3 != 1:
            raise ValueError('unsupported template chart')
        start, count, _ = f.row('chart.unilevel', chart >> 2)
        if count != 1 or len(obj.args) != 1:
            raise ValueError('expected one type parameter')
        formal = self.declaration(mod, start << 5 | 3)
        _, member = only(self.find(mod, 'method', 'poll', obj.name))
        if member[3] & 31 != 11:
            raise ValueError('expected method')
        fn = f.row('type.nonstatic-member-function', member[3] >> 5)
        pattern = self.type(mod, fn[0])
        result = pattern.substitute({formal.origin: obj.args[0]})
        if pattern == result or '?' in result.text():
            raise ValueError('incomplete substitution')
        return dict(owner=obj.text(), formal=formal.name, pattern=pattern.text(),
                    declaration=f.location(member), result=result.text())

    def calls_below(self, mod, expr):
        # MSVC lowers argument lifetimes to dyads and triads. Stop at the first call.
        f = self.units[mod]
        tag, i = expr & 63, expr >> 6
        if tag == 19:
            yield i
        elif tag in (15, 16):
            for arg in f.row('expr.dyad' if tag == 15 else 'expr.triad', i)[4:-1]:
                yield from self.calls_below(mod, arg)
        elif tag == 51:
            for arg in self.unpack(f, expr):
                yield from self.calls_below(mod, arg)

    def call_type(self, mod, row):
        key = row[2]
        if key & 31 == 6:
            key, = self.units[mod].row('type.pointer', key >> 5)
        return self.type(mod, key)
