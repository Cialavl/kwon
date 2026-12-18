"""Repeatable targeted checks for the mkvoc snapshot. Never invokes a compiler or the app."""
import argparse
import hashlib
import json
import re
import struct
from pathlib import Path
from time import perf_counter_ns as now

from ifc_types import Graph, BASE, indices
from lookup import Index, SETTINGS, MAIN, COMPONENTS, LAYOUT, WORKFLOWS, storage
from probe import simplify


def require(ok, message):
    if not ok:
        raise ValueError(message)


def chain(root, path):
    return root + ''.join(f'["{k}"_id]' for k in path.split())


class Local:
    """Only simple, unique auto& bindings in the first block of SettingsPage::bind."""
    declaration = re.compile(r'\s*auto\s*&\s*(\w+)\s*=\s*(\w+)((?:\["\w+"_id\])+)\s*;\s*')
    def __init__(self, source):
        self.bindings = {'root':'root'}
        self.lines = {}
        for no, line in enumerate(source.splitlines(), 1):
            if not 75 <= no <= 111:
                continue
            m = self.declaration.fullmatch(line)
            if m and m[2] in self.bindings:
                require(m[1] not in self.bindings, 'shadowed local')
                self.bindings[m[1]] = self.bindings[m[2]] + m[3]
                self.lines[m[1]] = no

    def expand(self, expr):
        token = re.match(r'\w+', expr)
        if token and token[0] in self.bindings:
            return self.bindings[token[0]] + expr[token.end():]
        return expr


def checks(index):
    general = 'setTabs tabGeneral tabGeneralWrap generalScroll tabGeneralCol pathsCard pathsCol'
    monitor = 'body content monitor '
    row = chain('root', general + ' rowRoot')
    first = chain('window', monitor + 'summary facts heading')
    second = chain('window', monitor + 'recent events head heading')
    inner = 'content source value'
    source = (BASE / 'llvm/pages_settings.cpp').read_text(encoding='utf-8-sig')
    local = Local(source)
    edited = chain('rowRoot', inner)
    require(edited not in source and row not in source, 'expected new expressions')
    require(local.bindings['rowRoot'] == row, 'local alias expansion failed')
    cases = {}
    def positive(expr, expected, site=None, members=None):
        result = index.query(local.expand(expr))
        require(result['status'] == 'ok' and result['type'] == expected, (expr, result))
        if site:
            require(result['site'] and result['site']['location'] == site, (expr, result))
            path, line = site.split(':')
            source_line = (BASE / 'src' / path).read_text(encoding='utf-8-sig').splitlines()[int(line)-1]
            last_id = re.findall(r'"[^"]+"_id', local.expand(expr))[-1]
            require(last_id in source_line, ('IFC call vs source', site, last_id))
        if members is not None:
            require(set(result['members']) == set(members), (expr, result))
        cases[expr] = result
    positive(row+'.on', 'voc::ui::PathRow&', 'page.ixx:19', ['onOpen','onBrowse'])
    positive(chain('root', general+' pathsHead'), 'voc::ui::SectionTitle&', 'page.ixx:18')
    positive(first+'.te', 'Mk::wg2::Label<"heading",void>&', 'main_layout.ixx:26',
             ['text','textFn','textColor'])
    positive(second, 'Mk::wg2::Label<"heading",void>&', 'main_layout.ixx:30')
    positive(edited, 'Mk::wg2::EllipsisLabel<"value",void,std::tuple<>>&', 'components_api.ixx:91')
    positive(chain('root', general + ' rowRoot ' + inner), cases[edited]['type'], 'components_api.ixx:91')
    bad = [(chain('root', general+' rowRooX'),8,'pathsCol'),
           (chain('root', general.rsplit(' ',1)[0]+' rowRoot'),7,'pathsCard'),
           (chain('window', monitor+'summary events head heading'),5,'summary'),
           (chain('root',general+' rowRoot content bad'),10,'content')]
    for expr, pos, parent in bad:
        result = index.query(expr)
        require(result['status']=='missing_id' and (result['step'],result['parent'])==(pos,parent)
                and 'type' not in result, (expr,result))
        cases[expr] = result
    unsupported = 'window["body"_id]["content"_id]["book"_id]["unknown"_id]'
    cases[unsupported] = index.query(unsupported)
    require(cases[unsupported]['status']=='unsupported', 'unmodeled lookup must not report a false error')
    require(len(index.jobs) == 9, 'expected nine Latest<T> fields')
    return dict(locals=local.lines, expanded_new_expression=local.expand(edited), cases=cases), local


def time_calls(work, count=10000):
    for i in range(200):
        work(i)
    samples = []
    for i in range(count):
        start = now()
        work(i)
        samples.append(now()-start)
    samples.sort()
    return dict(n=count, **{f'p{p}_us':round(samples[(count*p-1)//100]/1000,3) for p in (50,95,99)})


def measure(index, checked, local):
    source = (BASE/'llvm/pages_settings.cpp').read_text(encoding='utf-8-sig').splitlines()
    block = '\n'.join(source[:111])
    cases = list(checked['cases'])
    long_expr = checked['expanded_new_expression']
    edit = chain('rowRoot','content source value')
    return dict(
        path_11=time_calls(lambda i:index.query(long_expr)),
        mixed=time_calls(lambda i:index.query(local.expand(cases[i % len(cases)]))),
        rescan_local_111_lines_and_path=time_calls(lambda i:index.query(Local(block).expand(edit))),
        latest_substitution=time_calls(lambda i:index.graph.poll(index.graph.entry(
            WORKFLOWS,'field','rvc_speakers_task_','voc::App')[0]), 2000))


def verify_sources(g):
    # Compare only explicit module-source pairs, since two unrelated files are named page.ixx.
    paths = {}
    for name in (MAIN, LAYOUT, SETTINGS, COMPONENTS, WORKFLOWS, 'voc.tasks.tasks',
                 'voc.inference.service.rvc', 'mkui-window', 'mkui-types', 'mkui-builder',
                 'mkui-layout', 'mkui-controls_container', 'mkui-controls_atoms'):
        unit = g.units[name]
        folder = BASE/'src' if unit.source.endswith('.ixx') else BASE.parent/'mkui_type_probe'/'sdk'
        path = folder / unit.source
        digest = hashlib.sha256(path.read_bytes()).digest()
        require(any(row[-1]==3 and struct.pack('<8I',*row[1:-1])==digest
                    and Path(unit.string(unit.row('name.source-file',row[0]>>3)[0])).name == path.name
                    for _,row in indices(unit,'.msvc.trait.file-hash')), 'source/IFC mismatch '+name)
        paths[name] = dict(path=str(path),sha256=digest.hex())
    return paths


def abi(t):
    # DUMPBIN normalizes these aliases in the concrete storage instantiations we check.
    if t.name == 'Mk::ui::detail::Storage':
        return abi(storage(t))
    if t.name == 'Mk::wg2::detail::ResourceBases' and t.args[0].name=='void':
        return 'std::tuple<>'
    if t.name=='function()':
        return abi(t.args[0])+' __cdecl(void)'
    return t.name + ('<'+','.join(abi(a) for a in t.args)+'>' if t.args else '')


def at(idx, name, path):
    cur = idx.roots[name]
    for ident in path.split():
        cur = cur.children[ident]
    return cur


def compare_objects(idx):
    col = at(idx,'root','setTabs tabGeneral tabGeneralWrap generalScroll tabGeneralCol pathsCard pathsCol')
    mon = at(idx,'window','body content monitor')
    wanted = {'pathsCol':abi(col.slot), 'monitor':abi(mon.slot),
              'rowRoot':abi(col.children['rowRoot'].slot),
              'value':abi(col.children['rowRoot'].children['content'].children['source'].children['value'].slot),
              'heading':abi(mon.children['summary'].children['facts'].children['heading'].slot)}
    job = idx.jobs['rvc_speakers_task_']
    signature = job['result'] + ' __cdecl ' + job['owner'] + '::poll(void)'
    report = {}
    for name in ('conversion','settings','main'):
        records = hashed = functions = 0
        hits = {k:dict(count=0) for k in wanted}
        polls = []
        with (BASE/(name+'.symbols')).open('rb') as dump:
            for i, line in enumerate(dump,1):
                left, sep, right = line.partition(b' | ')
                if not sep:
                    continue
                records += 1
                hashed += right.startswith(b'??@')
                functions += b'notype ()' in left
                poll = right.startswith(b'?poll@?$Latest')
                if not poll and b'FixedString' not in right:
                    continue
                sig = simplify(right.partition(b' (')[2].decode('ascii','replace').rstrip().removesuffix(')'))
                if poll:
                    polls.append(dict(line=i, signature=sig, matched=sig.removeprefix('public: ')==signature))
                for ident, spelling in wanted.items():
                    if spelling in sig:
                        if not hits[ident]['count']:
                            hits[ident].update(first_line=i,symbol=left.split()[0].decode('ascii'))
                        hits[ident]['count'] += 1
        report[name] = dict(records=records, function_rows=functions, hash_names=hashed,
                            subtrees=hits, latest_polls=polls)
    require(any(e['matched'] for e in report['conversion']['latest_polls']), 'poll signature mismatch')
    for obj, keys in [('settings',['pathsCol','rowRoot','value']),('main',['monitor','heading'])]:
        for ident in keys:
            require(report[obj]['subtrees'][ident]['count']>0, 'missing OBJ signature for '+ident)
    return dict(objects=report, expected_storage=wanted, expected_poll=signature)


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument('--query', help='one absolute path or App task.poll(), read IFC files only by default')
    parser.add_argument('--settings-local', action='store_true',
                        help='resolve names at pages_settings.cpp line 112 using the captured source')
    parser.add_argument('--verify', action='store_true', help='run the approved snapshot checks')
    opts = parser.parse_args()
    if not opts.query and not opts.verify:
        parser.error('use --query or --verify')
    if opts.settings_local and not opts.query:
        parser.error('--settings-local requires --query')
    t0 = now()
    graph = Graph(BASE/'ifc')
    t1 = now()
    idx = Index(graph)
    t2 = now()
    if opts.query:
        expr = opts.query
        if opts.settings_local:
            local = Local((BASE/'llvm/pages_settings.cpp').read_text(encoding='utf-8-sig'))
            expr = local.expand(expr)
        print(json.dumps(dict(expression=expr, **idx.query(expr)),ensure_ascii=False,indent=2))
    if not opts.verify:
        return
    report = dict(ifcs=len(graph.units), semantic_modules=sorted(graph.touched),
                  entries=idx.entries, node_counts=idx.stats, latest=idx.jobs,
                  index_ms=dict(load_and_verify_ifc=round((t1-t0)/1e6,2),
                                build=round((t2-t1)/1e6,2), total=round((t2-t0)/1e6,2)))
    report['ifc_record_counts'] = {
        table:sum(unit.count(table) for unit in graph.units.values())
        for table in ('decl.field','decl.method','decl.template','decl.alias','decl.reference',
                      'expr.call','expr.template-id','expr.product-type-value')}
    manifest = json.loads((BASE/'inputs.json').read_text(encoding='utf-8'))
    report['references'] = {name:len(modules) for name,modules in manifest['references'].items()}
    require(set(graph.units) == {Path(path).stem for deps in manifest['references'].values()
                                 for path in deps.values()}, 'module list differs from .modmap snapshot')
    for name, info in manifest['files'].items():
        require(hashlib.sha256((BASE/name).read_bytes()).hexdigest()==info['sha256'],name+' changed')
    report['matched_sources'] = verify_sources(graph)
    report['ui'],local = checks(idx)
    report['query_times'] = measure(idx, report['ui'], local)
    start = now()
    report['comparison'] = compare_objects(idx)
    report['scan_symbol_dumps_ms'] = round((now()-start)/1e6,2)
    path = Path(__file__).with_name('evidence.json')
    path.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print('IFC',report['ifcs'],'modules visited',len(report['semantic_modules']),
          'UI cases',len(report['ui']['cases']),'Latest',len(idx.jobs))
    print(idx.stats,report['index_ms'])
    print(report['query_times'])
    print(report['comparison']['objects']['conversion']['latest_polls'])
    print('Read symbol dumps (ms)',report['scan_symbol_dumps_ms'])


if __name__ == '__main__':
    run()
