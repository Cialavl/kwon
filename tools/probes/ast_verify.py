"""Targeted checks on the isolated mkvoc snapshot. No compiler or application run."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

from ast_cases import run_cases, expect
from ast_demo import BASE, editor, cross_session
from ast_ifc import AstEngine
from cpp_ast import Parser, ParseError
from cross_probe import ORIGINAL, RECEIVERS, VARIANTS, describe, benchmark as cross_benchmark
from editor_probe import NEW, RENAME, insert, expression, absence, benchmark
from ifc_cpp import Unsupported, Invalid


def compare_definitions(tree,unit):
    # IFC function/method names use NameIndex. Constructors store "{ctor}".
    positions = set()
    for table in ('decl.method','decl.function','decl.constructor'):
        for i in range(unit.count(table)):
            row = unit.row(table,i)
            if not row[1] or not unit.location(row).startswith(unit.source+':'):
                continue
            name = unit.string(row[0]) if table=='decl.constructor' else unit.name(row[0])
            positions.add((name,unit.row('src.line',row[1])[1],row[2]))
    matched = Counter()
    for node in tree.root.walk('FunctionDefinition'):
        core = node.one('declarator').one('coreDeclarator')
        loc = tree.location(core.start)
        pos = loc['line'],loc['utf8']
        if (node.name,*pos) in positions:
            matched['named'] += 1
        else:
            parent = node.parent
            while parent and parent.kind!='ClassSpecifier':
                parent = parent.parent
            expect(parent and any(n.kind=='NameId' and n.text==node.name for n in parent.children)
                   and ('{ctor}',*pos) in positions,(unit.source,pos,node.name))
            matched['constructors'] += 1
    return dict(matched)


def snapshots(engine):
    files = json.loads((BASE/'inputs.json').read_text(encoding='utf-8'))['files']
    for key,unit in engine.units.items():
        expect(sha256(unit.data).hexdigest()==files['ifc/'+key+'.ifc']['sha256'],key)
    paths = [BASE/k for k in files if k.startswith('llvm/')]
    paths += [BASE/'cross_src'/n for n in ('form_with_results.ixx','page_train.ixx','synthesis_api.ixx')]
    expect(len(paths)==13,'snapshot scope')
    evidence,sample = [],None
    for path in sorted(paths):
        data = path.read_bytes()
        digest = sha256(data).hexdigest()
        rel = path.relative_to(BASE).as_posix()
        if rel in files:
            expect(digest==files[rel]['sha256'],rel)
        text = data.decode('utf-8-sig')
        tree = engine.parser.parse(text,rel)
        summary = tree.summary()
        want = re.findall(r'(?m)^\s*(?:export\s+)?(import\s+[^;]+;)',text)
        expect(summary['imports']==want,('imports',rel))
        expect(tree.root.kind==('ModuleUnit' if path.suffix=='.ixx' else 'TranslationUnit'),rel)
        for d in tree.diagnostics:
            expect(path.name=='rvc_conversion.cpp' and d['category']=='include'
                   and 'cmath' in d['message'],(rel,d))
        for n in tree.root.walk():
            if n.parent:
                expect(n.parent.start<=n.start<=n.end<=n.parent.end,(rel,n.kind,n.line))
            if n.start==n.end:
                expect(n.kind=='Declarator',('empty range',rel,n.kind))
            if n.kind=='AmbiguousStatement':
                call = n.one('expressionAlternative')
                expect(call.kind=='CallExpression' and call.text+';'==n.one('declaration').text,n.text)
        row = dict(path=rel,sha256=digest,bytes=len(data),nodes=summary['nodes'],root=tree.root.kind,
                   imports=want,wrapped=tree.wrapped,adaptations=tree.adaptations,
                   diagnostics=tree.diagnostics,empty_declarators=tree.recovered_ranges,
                   functions=summary['kinds'].get('FunctionDefinition',0))
        if path.suffix=='.ixx':
            matches = [m for m,f in engine.units.items() if f.source==path.name
                       and engine.source_matches(m,data)]
            expect(len(matches)==1,(rel,matches))
            row['module'] = matches[0]
            row['ifc_positions'] = compare_definitions(tree,engine.units[matches[0]])
        if path.name=='form_with_results.ixx':
            sample = tree.dump()
        evidence.append(row)
    expect(sample,'sample tree')
    return evidence,sample


def must_fail(fn,exceptions):
    try:
        fn()
    except exceptions as exc:
        return str(exc)
    raise AssertionError('unexpected stale or unsupported result')


def edit_controls(engine):
    ed = editor(engine)
    report = dict(absence=absence(ed.source,[NEW,RENAME,'totals']))
    matches = report['absence']['matches']
    expect(not any(matches[NEW].values()) and not any(matches[RENAME].values()),'IDs already stored')
    expect(matches['totals']['constant'],'no positive control')
    expect(ed.project(ed.source)==ed.view,'original view')
    report['definition'] = ed.definition(87,34)
    expect(report['definition']['qualified']=='Mk::ui::BoxSpec::View'
           and report['definition']['location']=='builder.cppm:168','alias definition')
    report['not_use'] = must_fail(lambda:ed.definition(87,7),Unsupported)
    changed = [insert(ed.source,kind,NEW) for kind in ('label','button')]
    for text,want in zip(changed,('Label','Button')):
        ed.project(text)
        result = ed.query(expression(NEW))
        expect(result.startswith('Mk::wg2::'+want+'<"'+NEW+'"') and result.endswith('&'),result)
        report[want] = result
    ed.project(insert(ed.source,'button',RENAME))
    report['renamed'] = ed.query(expression(RENAME))
    report['removed'] = must_fail(lambda:ed.query(expression(NEW)),Invalid)
    broken = changed[0].replace('label("'+NEW+'"_id, "Latency")','label(')
    report['broken'] = must_fail(lambda:ed.project(broken),(Unsupported,ParseError))
    report['blocked'] = must_fail(lambda:ed.query(expression(RENAME)),Unsupported)
    expect(ed.project(ed.source)==ed.view,'restored original')
    report['missing'] = must_fail(lambda:ed.query(expression(NEW)),Invalid)
    def alternate(i):
        ed.project(changed[i%2])
        want = report[('Label','Button')[i%2]]
        expect(ed.query(expression(NEW))==want,'stale edit')
    report['warm_edit_and_query'] = benchmark(alternate,n=40)
    return report


def edit_provider(engine):
    session,text = cross_session(engine)
    expect(not session.failed,session.failed)
    expect(len(session.dependents)==2 and {x.module for x in session.dependents}==set(RECEIVERS),'receivers')
    controls = {site:session.cache[site] for site in session.other}
    expect(len(controls)==6 and text.count(ORIGINAL)==1,'scope')
    results = {}
    for name,expr in VARIANTS.items():
        expect(session.edit(text.replace(ORIGINAL,expr)),session.failed)
        results[name] = [describe(session,site,name) for site in session.dependents]
    failed = []
    for bad in ('','row(body).children('):
        expect(not session.edit(text.replace(ORIGINAL,bad)),'expected rejected edit')
        expect(all(s not in session.cache for s in session.dependents),'old answers remain')
        for site in session.dependents:
            must_fail(lambda:session.query(site,['test']),Unsupported)
        failed.append(session.failed)
    expect(session.edit(text),session.failed)
    for site in session.dependents:
        describe(session,site,'original')
    timing = cross_benchmark(session,text,n=40)
    expect(all(session.cache[k] is v and session.evaluations[k]==1 for k,v in controls.items()),'unrelated calls')
    return dict(revisions=results,failed=failed,restored=True,unchanged=len(controls),warm=timing)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--save',action='store_true',help='write evidence and a sample tree next to this file')
    opts = ap.parse_args()
    with Parser() as parser:
        engine = AstEngine(BASE/'ifc',parser)
        rows,sample = snapshots(engine)
        cases = run_cases(parser)
        controls = edit_controls(engine)
        provider = edit_provider(engine)
        warm = {}
        for rel in ('cross_src/form_with_results.ixx','llvm/main_layout.ixx'):
            text = (BASE/rel).read_bytes().decode('utf-8-sig')
            warm[rel] = benchmark(lambda i:parser.parse(text,rel).require_clean(),n=40)
        summary = dict(frontend=sample['summary']['frontend'],files=len(rows),ifcs=len(engine.units),
                       nodes=sum(r['nodes'] for r in rows),imports=sum(len(r['imports']) for r in rows),
                       ambiguous=sum(r['adaptations'].get('ambiguous_statement',0) for r in rows),
                       placeholders=sum(r['empty_declarators'] for r in rows),
                       positions=sum(sum(r.get('ifc_positions',{}).values()) for r in rows),
                       diagnostics=[d for r in rows for d in r['diagnostics']],cases=len(cases),
                       parse=warm,edit=controls['warm_edit_and_query'],cross=provider['warm'])
    if opts.save:
        report = dict(summary=summary,sources=rows,syntax=cases,editor=controls,cross=provider)
        for name,value in [('ast_evidence.json',report),('ast_sample.json',sample)]:
            Path(__file__).with_name(name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',
                                                      encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
