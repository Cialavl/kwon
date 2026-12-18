"""Inputs and independently specified UTF-16 expectations for protocol v1."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent / 'fixture'
WORKSPACE = dict(root=str(ROOT), buildDirectory='', configuration='', target='')
ONE = 'int sample(int x);\r\nint use() { return sample(7); }\r\nint sample(int x) { return x; }\r\n'
CALLER = (ROOT / 'caller.cpp').read_text(encoding='utf-8')
API = (ROOT / 'api.hpp').read_text(encoding='utf-8')
EDIT = '\ufeff// unsaved\r\n/*中😀*/ inline int compute(int n) { return n + 2; }\r\n'


def file(name, version, text):
    return dict(path=str(ROOT / name), version=version, text=text)


def request(i, name, version, line, character, *, op='definition', files=(), closed=()):
    return dict(id=i, op=op, workspace=WORKSPACE, path=str(ROOT / name), version=version,
                line=line, character=character, files=list(files), closed=[str(ROOT / p) for p in closed])


def hit(name, line, start, end):
    return dict(value=[dict(path=str(ROOT / name), range=dict(
        start=dict(line=line, character=start), end=dict(line=line, character=end)))])


# Each batch is written before waiting for any response. Navigation uses the
# extension's original wire format, including files/closed on the first query.
def navigation():
    declaration = hit('one.cpp', 0, 4, 10)
    body = hit('one.cpp', 2, 4, 10)
    yield [('call', request(1, 'one.cpp', 1, 1, 21, files=[file('one.cpp', 1, ONE)]), declaration)]
    yield [('implementation', request(2, 'one.cpp', 1, 1, 21, op='implementation'), body)]
    yield [('declaration to body', request(3, 'one.cpp', 1, 0, 4), body)]
    yield [('body to declaration', request(4, 'one.cpp', 1, 2, 5), declaration)]
    yield [('no self jump', request(5, 'one.cpp', 1, 2, 5, op='implementation'), dict(value=[]))]
    yield [('wrong version', request(6, 'one.cpp', 2, 1, 21), dict(error='stale document'))]
    baseline = hit('api.hpp', 0, 11, 18)
    edited = hit('api.hpp', 1, 19, 26)
    yield [('include', request(7, 'caller.cpp', 1, 1, 20, closed=['one.cpp'],
                               files=[file('caller.cpp', 1, CALLER), file('api.hpp', 1, API)]), baseline)]
    yield [('unsaved header', request(8, 'caller.cpp', 1, 1, 20, files=[file('api.hpp', 2, EDIT)]), edited)]
    yield [('undo', request(9, 'caller.cpp', 1, 1, 20, files=[file('api.hpp', 3, API)]), baseline)]
    yield [('reopen', request(10, 'caller.cpp', 1, 1, 20, closed=['api.hpp'],
                              files=[file('api.hpp', 1, EDIT)]), edited)]
    yield [('back to disk', request(11, 'caller.cpp', 1, 1, 20, closed=['api.hpp']), baseline)]
    local = '\ufeff/*中😀*/ int 变量;\r\n/*中😀*/ int read() { return 变量; }\r\n'
    yield [('UTF-16', request(12, '编辑.cpp', 1, 1, 28, files=[file('编辑.cpp', 1, local)]),
            hit('编辑.cpp', 0, 12, 14))]
    yield [('closed', request(13, '编辑.cpp', 1, 1, 28, closed=['编辑.cpp']), dict(error='stale document'))]
    # Same version, line and column in two files, with distinct bindings.
    other = 'int number;\nint ask() { return number; }\n'
    yield [('another document', request(14, 'other.cpp', 1, 1, 20, files=[file('other.cpp', 1, other)]),
            hit('other.cpp', 0, 4, 10))]
    yield [('switch back', request(15, 'caller.cpp', 1, 1, 20), baseline)]
    changed = '#include "api.hpp"\nint compute(int n) { return n; }\nint run() { return compute(7); }\n'
    yield [('separate declaration', request(16, 'caller.cpp', 2, 2, 20, files=[
        file('api.hpp', 1, 'int compute(int n);\n'), file('caller.cpp', 2, changed)]),
        hit('api.hpp', 0, 4, 11))]
    yield [('separate body', request(17, 'caller.cpp', 2, 2, 20, op='implementation'),
            hit('caller.cpp', 1, 4, 11))]


def lifecycle():
    yield [('initialize', dict(id=20, op='initialize', workspace=WORKSPACE),
            dict(value=dict(engine='kwon-native', protocol=1, clang='23.1.7')))]
    yield [('unknown', dict(id=21, op='hover'), dict(error='unsupported operation: hover'))]
    yield [('sync', dict(id=22, op='sync', files=[file('CALLER.cpp', 3, CALLER), file('API.hpp', 2, EDIT)]),
            dict(value=True))]
    yield [('case folding', request(23, 'caller.cpp', 3, 1, 20), hit('api.hpp', 1, 19, 26))]
    yield [('older update', dict(id=24, op='sync', closed=[str(ROOT / 'caller.cpp')],
                                 files=[file('api.hpp', 1, API)]), dict(error='stale document'))]
    yield [('failed sync is atomic', request(25, 'caller.cpp', 3, 1, 20), hit('api.hpp', 1, 19, 26))]
    yield [('surrogate boundary', request(26, 'api.hpp', 2, 1, 4), dict(error='invalid UTF-16 column'))]
    yield [('line overrun', request(27, 'caller.cpp', 3, 0, 40), dict(error='invalid UTF-16 column'))]
    yield [('encoding', dict(id=28, op='sync', files=[dict(file('api.hpp', 3, API), encoding='gbk')]),
            dict(error='expected UTF-8 source'))]
    # Give the reader time to observe the following control messages even on a
    # warm frontend. Install the large buffer before sending the small burst.
    heavy = CALLER + ''.join(f'int padding_{i};\n' for i in range(5000))
    yield [('prepare burst', dict(id=29, op='sync', files=[file('caller.cpp', 4, heavy)]), dict(value=True))]
    yield [('cancelled query', request(30, 'caller.cpp', 4, 1, 20), dict(error='cancelled')),
           ('cancel', dict(id=31, op='cancel', requestId=30), dict(value=True))]
    yield [('late cancel', dict(id=32, op='cancel', requestId=30), dict(value=False))]
    yield [('stale header', request(33, 'caller.cpp', 4, 1, 20), dict(error='stale document')),
           ('stale edit', request(34, 'caller.cpp', 4, 1, 20, files=[file('api.hpp', 3, API)]),
            dict(error='stale document')),
           ('latest edit', request(35, 'caller.cpp', 4, 1, 20, files=[file('api.hpp', 4, EDIT)]),
            hit('api.hpp', 1, 19, 26))]
    yield [('old target', request(36, 'caller.cpp', 4, 1, 20), dict(error='stale document')),
           ('new target', dict(id=37, op='sync', workspace=dict(WORKSPACE, target='other')), dict(value=True))]
    yield [('parse error', request(38, 'bad.cpp', 1, 0, 0, files=[file('bad.cpp', 1, '#error missing')]),
            dict(error='Clang parsing failed'))]
    yield [('after error', request(39, 'caller.cpp', 5, 1, 20, files=[file('caller.cpp', 5, CALLER)]),
            hit('api.hpp', 1, 19, 26))]
    yield None  # Kill only the replay's own child and start a fresh process.
    yield [('empty after restart', request(40, 'caller.cpp', 5, 1, 20), dict(error='stale document'))]
    yield [('reconnect', request(41, 'caller.cpp', 5, 1, 20,
                                 files=[file('caller.cpp', 5, CALLER), file('api.hpp', 4, EDIT)]),
            hit('api.hpp', 1, 19, 26))]
    text = 'static_assert(__cplusplus >= 202302L);\nint n;\nint use() { return n; }'
    yield [('C++23 mode', request(42, 'mode.cpp', 1, 2, 19, files=[file('mode.cpp', 1, text)]),
            hit('mode.cpp', 1, 4, 5))]
    root = ROOT / 'second'
    second = dict(WORKSPACE, root=str(root))
    yield [('root alias', dict(request(43, 'caller.cpp', 5, 1, 20),
                               workspace=dict(WORKSPACE, root=str(ROOT).upper() + '/')),
            hit('api.hpp', 1, 19, 26))]
    yield [('root switch', dict(request(44, 'caller.cpp', 5, 1, 20), workspace=second),
            dict(error='stale document'))]
    yield [('new project', dict(request(45, 'second/caller.cpp', 1, 1, 20, files=[
        file('second/caller.cpp', 1, CALLER), file('second/api.hpp', 1, API)]), workspace=second),
        hit('second/api.hpp', 0, 11, 18))]
    yield [('no previous overlay', request(46, 'caller.cpp', 5, 1, 20, files=[file('caller.cpp', 5, CALLER)]),
            hit('api.hpp', 0, 11, 18))]
    yield [('shutdown', dict(id=47, op='shutdown'), dict(value=True))]
