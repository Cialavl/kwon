"""Read a narrow set of MSVC IFC 0.44 records. No compiler, SDK binary, or source parser.
Record layouts: https://github.com/microsoft/ifc/tree/main/include/ifc
"""
import hashlib
import struct
from pathlib import PureWindowsPath


class Interface:
    def __init__(self, path):
        self.data = data = path.read_bytes()
        if data[:4] != b'TQE\x1a' or data[36:38] != b'\x00\x2c':
            raise ValueError(f'Expected IFC 0.44: {path}')
        if hashlib.sha256(memoryview(data)[36:]).digest() != data[4:36]:
            raise ValueError(f'Bad IFC checksum: {path}')
        self.checksum = data[4:36].hex()
        self.strings, size, _, src, _, offset, count = struct.unpack_from('<7I', data, 44)
        self.end = self.strings + size
        self.source = PureWindowsPath(self.string(src)).name
        self.tables = {}
        for i in range(count):
            name, base, rows, width = struct.unpack_from('<4I', data, offset + 16 * i)
            if base + rows * width > len(data):
                raise ValueError(f'Bad partition: {path}')
            self.tables[self.string(name)] = base, rows, width

    def string(self, pos):
        start = self.strings + pos
        return self.data[start:self.data.index(b'\0', start, self.end)].decode('utf-8')

    def count(self, table):
        return self.tables.get(table, (0, 0, 0))[1]

    def row(self, table, i):
        start, count, width = self.tables[table]
        if not 0 <= i < count or width % 4:
            raise ValueError((table, i, count, width))
        return struct.unpack_from(f'<{width // 4}I', self.data, start + width * i)

    def name(self, name):
        # NameIndex low 3 bits = sort. Identifiers index strings directly.
        tag, i = name & 7, name >> 3
        if tag == 0:
            return self.string(i)
        if tag in (1, 3):
            table = {1: 'name.operator', 3: 'name.literal'}[tag]
            return 'operator' + self.string(self.row(table, i)[0])
        return None

    def location(self, rec):
        file, line = self.row('src.line', rec[1])
        path = self.string(self.row('name.source-file', file >> 3)[0])
        return f'{PureWindowsPath(path).name}:{line}'

    def declarations(self, table, names):
        for i in range(self.count(table)):
            row = self.row(table, i)
            name = self.name(row[0])
            if name in names:
                yield i, name, row

    def template_members(self, name):
        # decl.template -> DeclIndex(scope) -> one-based ScopeIndex -> member sequence.
        templates = list(self.declarations('decl.template', {name}))
        if len(templates) != 1:
            raise ValueError(f'A single primary template expected for {name}')
        idx, _, decl = templates[0]
        if decl[5] & 31 != 6:
            raise ValueError('Expected a class definition')
        scope = self.row('decl.scope', decl[5] >> 5)
        begin, n = self.row('scope.desc', scope[5] - 1)
        result = {}
        for j in range(begin, begin + n):
            key, = self.row('scope.member', j)
            kind = {2: 'variable', 4: 'field', 16: 'method'}.get(key & 31)
            if kind is None:
                continue  # constructors, templates and inherited members excluded
            member = self.row('decl.' + kind, key >> 5)
            if member[4] != (idx << 5 | 10):
                raise ValueError('Member belongs to a different template')
            ident = self.string(member[0]) if kind == 'field' else self.name(member[0])
            result[ident] = dict(kind=kind, location=self.location(member), type_index=hex(member[3]))
        return result


def index_interfaces(folder):
    wanted = {
        'mkui-builder': {'operator""_id', 'label', 'labelText', 'column'},
        'mkui-types': {'window', 'EngineCore', 'widgetRef', 'IdTag', 'FixedString'},
        'mkui-window': {'window', 'LayoutView', 'mountLayout', 'operator[]'},
        'mkui-engine': {'EngineCore'}, 'mkui-controls_atoms': {'Label'},
        'mkui-layout': {'BasicVBoxStorage', 'operator[]', 'childIndexById', 'at'},
        'std': {'tuple', 'optional', 'vector'}
    }
    parts, decls = {}, []
    for path in sorted(folder.glob('*.ifc')):
        unit = Interface(path)
        matched = []
        for i in range(unit.count('.msvc.trait.file-hash')):
            file, *digest, kind = unit.row('.msvc.trait.file-hash', i)
            origin = PureWindowsPath(unit.string(unit.row('name.source-file', file >> 3)[0]))
            source = folder.parent / 'sdk' / origin.name
            if source.suffix == '.cppm' and source.is_file():
                if kind != 3 or hashlib.sha256(source.read_bytes()).digest() != struct.pack('<8I', *digest):
                    raise ValueError(f'IFC source mismatch: {source}')
                matched.append(source.name)
        parts[path.stem] = dict(source=unit.source, sha256_body=unit.checksum,
                                matching_sources=matched,
                                records={k: unit.count('decl.' + k) for k in
                                         ('scope', 'template', 'field', 'method', 'partial-specialization')})
        if path.stem == 'mkui-controls_atoms':
            members = unit.template_members('Label')
        if path.stem == 'mkui-builder':
            for i in range(unit.count('decl.alias')):
                alias = unit.row('decl.alias', i)
                if unit.string(alias[0]) != 'View' or alias[4] & 31 != 10:
                    continue
                owner = unit.row('decl.template', alias[4] >> 5)
                decls.append(dict(module=path.stem, table='decl.alias', index=i,
                                  name=unit.name(owner[0]) + '::View', location=unit.location(alias)))
        if path.stem not in wanted:
            continue
        for table in ['decl.template', 'decl.scope']:
            for idx, name, row in unit.declarations(table, wanted[path.stem]):
                decls.append(dict(module=path.stem, table=table, index=idx, name=name,
                                  location=unit.location(row), definition_index=row[5]))
    return parts, decls, members
