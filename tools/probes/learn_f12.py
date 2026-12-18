"""Exercise all mkui_learn lessons through Kwon's editor definition requests."""
import argparse
from collections import Counter,defaultdict
import hashlib
import json
from pathlib import Path
import re
import sys

from cpp_ast import Parser
from cpp_navigation import source_roots
from cpp_symbols import position
from f12_history import Reading, targets
from semantic_server import Project, installed_library
from stl_reference import VC
from stl_cycle import label, write_csv
from stl_history import BUILD, backend_digest, normal
from voc_f12 import sites, target
from learn_review import additional

PROJECT = Path(__file__).resolve().parents[2]/'mkui_learn'
SUITE = 'mkui-learn'
# Reviewed declarations in the installed interface. Fail closed if the SDK
# moved or a signature no longer matches the checked source.
INTERFACES = {
    'mkui': ('mkui.cppm',1,'export module mkui;'),
    'engine': ('engine.cppm',34,'EngineCore& engine();'),
    'run': ('engine.cppm',82,'int run();'),
    'Window': ('engine.cppm',212,'class Window final {'),
    'View': ('window.cppm',468,'class View {'),
    'show': ('engine.cppm',251,'void show() const { ref_.show(); }'),
    'inputTextString': ('builder.cppm',77,'auto inputTextString(IdTag<Id>)'),
    'labelText': ('builder.cppm',78,'auto labelText(IdTag<Id>)'),
    'label': ('builder.cppm',155,'auto label(IdTag<Id>, std::string text)'),
    'button': ('builder.cppm',158,'auto button(IdTag<Id>, std::string text)'),
    'progressBar': ('builder.cppm',161,'auto progressBar(IdTag<Key>)'),
    'fragment': ('builder.cppm',189,'auto fragment(S... values)'),
    'margin': ('builder.cppm',227,'BoxBuilder margin(float value)'),
    'card.margin': ('builder.cppm',275,'CardBuilder margin(float value)'),
    'spacing': ('builder.cppm',228,'BoxBuilder spacing(float value)'),
    'children': ('builder.cppm',233,'auto children(S... specs)'),
    'column': ('builder.cppm',242,'auto column(IdTag<Id>)'),
    'row': ('builder.cppm',243,'auto row(IdTag<Id>)'),
    'component': ('builder.cppm',447,'auto component(IdTag<Key>, C value)'),
}


def snapshot(project):
    sdk,src = next((s,r) for s,r in source_roots() if (s/'mkui.cppm').is_file())
    bmi = installed_library(sdk)
    files = sorted(f for f in (project/'samples').glob('lesson*/**/*') if f.suffix in ('.cpp','.cppm'))
    lessons = {f.relative_to(project).parts[1] for f in files}
    if len(lessons)<48 or {d[:8] for d in lessons}!={f'lesson{i:02}' for i in range(len(lessons))}:
        raise ValueError('Expected consecutive lessons starting with lesson00')
    if any(sum(f.name=='main.cpp' and f.relative_to(project).parts[1]==name for f in files)!=1
           for name in lessons) or len(files)<66:
        raise ValueError('Incomplete lesson source tree')
    inputs = {f.relative_to(project):f.read_bytes() for f in files}
    for f in sorted(bmi.glob('*.ifc')):
        inputs[Path('bmi')/f.name] = f.read_bytes()
    if Path('bmi/mkui.ifc') not in inputs:
        raise ValueError('No installed MKUI IFC')
    for f in sorted(sdk.glob('*.cppm')):
        raw = f.read_bytes()
        if raw!=(llvm/f.name).read_bytes():
            raise ValueError('Installed source differs from checkout: '+f.name)
        inputs[Path('interfaces')/f.name] = raw
    manifest = {p.as_posix():hashlib.sha256(raw).hexdigest() for p,raw in inputs.items()}
    digest = hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest()
    root = BUILD/'learn-f12'/digest
    for path,raw in inputs.items():
        copy = root/path
        if copy.exists():
            if copy.read_bytes()!=raw:
                raise ValueError('Changed snapshot '+str(copy))
        else:
            copy.parent.mkdir(parents=True,exist_ok=True)
            copy.write_bytes(raw)
    return root,src,manifest,sorted(root/f.relative_to(project) for f in files)


def coord(path,text,offset):
    row = text.count('\n',0,offset)+1
    col = len(text[text.rfind('\n',0,offset)+1:offset].encode('utf-16-le'))//2+1
    return normal(str(path)),row,col


def declarations(src):
    result = {}
    for word,(file,line,fragment) in INTERFACES.items():
        path = llvm/file
        row = path.read_text(encoding='utf-8-sig').splitlines()[line-1]
        if fragment not in row:
            raise ValueError(f'Review declaration in {file}:{line} for {word}')
        offset = row.index(fragment)+fragment.index(word.partition('.')[2] or word)
        result[word] = normal(str(path)),line,coord(path,row,offset)[2]
    vc = VC
    for key,file,line,needle,word in [
            ('Mk.ui',llvm/'builder.cppm',9,'export namespace Mk::ui {','Mk'),
            ('ui',llvm/'builder.cppm',9,'export namespace Mk::ui {','ui'),
            ('Mk.engine',llvm/'engine.cppm',10,'export namespace Mk {','Mk'),
            ('Mk.window',llvm/'window.cppm',12,'export namespace Mk {','Mk'),
            ('std',vc.parent/'modules/std.ixx',37,'export module std;','std'),
            ('namespace.std',vc/'yvals_core.h',1928,'namespace std {','std'),
            ('move',vc/'type_traits',1634,'move(_Ty&& _Arg)','move'),
            ('to_string',vc/'string',464,'string to_string(int _Val)','to_string'),
            ('println',vc/'print',313,'void println(const format_string','println'),
            ('format',vc/'format',3076,'string format(const format_string','format'),
            ('clamp',vc/'algorithm',11941,'clamp(const _Ty& _Val','clamp'),
            ('numeric_limits',vc/'limits',70,'class numeric_limits :','numeric_limits'),
            ('int64_t',vc/'stdint.h',21,'int64_t;','int64_t'),
            ('sleep_for',vc/'thread',222,'void sleep_for(','sleep_for'),
            ('milliseconds',vc/'__msvc_chrono.hpp',543,'using milliseconds =','milliseconds'),
            ('string',vc/'xstring',3540,'using string  = basic_string<char','string')]:
        row = file.read_text(encoding='utf-8-sig').splitlines()[line-1]
        offset = row.index(needle)+needle.index(word)
        result[key] = normal(str(file)),line,coord(file,row,offset)[2]
    return result


def lesson_symbols(files):
    symbols = defaultdict(list)
    for file in files:
        text = file.read_text(encoding='utf-8-sig')
        for m in re.finditer(r'(?m)^(?:export )?(?:module|struct|using|namespace)\s+([\w.]+(?::[\w.]+)?)\s*[;={]',text):
            if m[0].startswith('module '):continue
            symbols[m[1]].append(coord(file,text,m.start(1)))
        for m in re.finditer(r'(?m)^\s*(?:export )?auto (layout|actions)\s*\(',text):
            symbols[file.name,m[1]].append(coord(file,text,m.start(1)))
    return {name:points[0] for name,points in symbols.items() if len(points)==1}


def expected(symbols,sdk,text,start,w,role):
    before = text[:start].rstrip()
    after = text[start+len(w):].lstrip()
    if role=='module':
        return sdk.get(w) or symbols.get(w)
    if w=='Mk':
        for child,key in [('ui','Mk.ui'),('Window','Mk.engine'),('View','Mk.window'),('engine','Mk.engine')]:
            if re.match('::'+child+r'\b',after):
                return sdk[key]
    if w=='ui' and before.endswith('Mk::'):
        return sdk['ui']
    if w=='std' and after.startswith('::') and 'import std;' in text:
        return sdk['namespace.std']
    if 'import std;' in text:
        if w in ('println','format') and before.endswith('std::') and after.startswith('("'):
            return sdk[w]
        if w=='to_string' and before.endswith('std::') and (
                re.match(r'\((?:\+\+)?count\)',after) and 'int count{};' in text or
                after.startswith('(++*value)') and 'int* value =' in text):
            return sdk[w]
        if w in ('string','int64_t','numeric_limits','clamp','move') and before.endswith('std::'):
            return sdk[w]
        if w=='sleep_for' and before.endswith('std::this_thread::'):
            return sdk[w]
        if w=='milliseconds' and before.endswith('std::chrono::'):
            return sdk[w]
    if w in ('Window','View','engine') and before.endswith('Mk::'):
        return sdk[w]
    if w=='run' and before.endswith('Mk::engine().'):
        return sdk[w]
    if w=='show':
        owner = re.search(r'\b(\w+)\.$',before)
        if owner and re.search(r'\b(?:Mk::Window<\w+>|WorkbenchWindow|CounterWindow) '+owner[1]+r'\b',text):
            return sdk[w]
    if w=='margin' and re.search(r'\bcard\([^()]*\)\.$',before):
        return sdk['card.margin']
    if w in ('margin','spacing','children') and before.endswith('.') and after.startswith('('):
        return sdk[w]
    if w in ('row','column','button','label','inputTextString','progressBar','component','labelText','fragment'):
        if after.startswith('(') and not before.endswith(('.', '->')) and 'using namespace Mk::ui;' in text:
            return sdk[w]
    if w=='actions' and 'import learn.actions;' in text:
        return symbols.get(('actions.cppm',w))
    if w=='layout':
        for owner,file in [('CounterHeader','header.cppm'),('CounterButtons','buttons.cppm'),
                           ('TaskButtons','task_buttons.cppm'),('TaskUI','task_layout.cppm')]:
            if before.endswith(owner+'::'):
                return symbols.get((file,w))
    if role in ('name','qualified') and not before.endswith('::'):
        return symbols.get(w)


def inspect(session,files,sdk,src):
    # Keep only immutable IFC data between lessons. Close all translation
    # units before switching catalogs, even for identical module names.
    if session.versions or session.index.units:
        raise RuntimeError('A unit leaked from the preceding lesson')
    session.recent.clear()
    # The editor has no precomputed provider list for ordinary workspaces.
    # Exercise the same discovery path, including unopened module files.
    symbols = lesson_symbols(files)
    for file in files:
        text = file.read_text(encoding='utf-8-sig')
        u = session.change(str(file),text,1)
        for offset,word,role in sites(u):
            if role in ('decl','directive','body'):
                continue
            expected_point = expected(symbols,sdk,text,offset,word,role)
            if word=='app':
                decl = re.search(r'\b(?:Mk::Window<\w+>|WorkbenchWindow) (app);',text)
                if decl and decl.start(1)<offset:
                    expected_point = coord(file,text,decl.start(1))
            checked = [expected_point] if expected_point else additional(src,file,text,offset,word,role)
            reference = targets(checked) if checked else ''
            key = (*coord(file,text,offset),word)
            try:
                request = dict(op='definition',path=str(file),version=1,**position(u.tree,offset))
                results = [target(hit,word) for hit in (session.request(request) or ())]
                actual = targets((normal(p),l,c) for p,l,c,_ in results)
                if not actual:
                    status = 'missing'
                elif not all(ok for _,_,_,ok in results):
                    status = 'invalid'
                elif ':'.join(map(str,key[:3])) in actual.split(' | '):
                    status = 'self'
                elif reference:
                    status = 'exact' if actual==reference else 'different'
                else:
                    status = 'unconfirmed'
                state = 'pass' if status=='exact' else ('fail' if reference or status in ('invalid','self') else 'unknown')
                reading = Reading(key,actual,reference,state,role+' / '+status)
            except Exception as exc:
                status = 'error'
                reading = Reading(key,'',reference,'error',repr(exc))
            yield reading,role,status,len(u.tree.diagnostics)
        session.close(str(file))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('name',type=label)
    cli.add_argument('--project',type=Path,default=PROJECT)
    cli.add_argument('--suite',type=label,default=SUITE)
    args = cli.parse_args()
    root,src,manifest,files = snapshot(args.project.resolve())
    family = defaultdict(list)
    for file in files:
        family[file.relative_to(root).parts[1]].append(file)
    sdk = declarations(src)
    rows,detail,stats = [],[],[]
    folder = BUILD/'functional'/args.suite/args.name
    if folder.exists():
        raise ValueError('Run name already used under '+str(folder.parent))
    stamp = backend_digest()
    with Parser() as parser:
        session = Project(parser,'',library=root/'bmi')
        for lesson,group in sorted(family.items()):
            by_file = defaultdict(Counter)
            diagnostics = {}
            for r,role,status,issues in inspect(session,group,sdk,src):
                f,l,c,w = r.key
                rows.append(r)
                by_file[f][status] += 1
                diagnostics[f] = issues
                detail.append(dict(lesson=lesson,file=f,line=l,col=c,word=w,role=role,status=status,
                                   expected=r.expected,actual=r.actual,evidence=r.evidence))
            for f in group:
                name = normal(str(f))
                if name not in by_file:
                    raise ValueError('No queries in '+str(f))
                stats.append(dict(lesson=lesson,file=name,diagnostics=diagnostics[name],
                                  queries=sum(by_file[name].values()),**by_file[name]))
    if stamp!=backend_digest() or root!=snapshot(args.project.resolve())[0]:
        raise ValueError('Inputs changed during the run')
    if any(not any(r['lesson']==lesson and r['expected'] and r['word']=='run' for r in detail)
           for lesson in family):
        raise ValueError('Incomplete engine call coverage')
    counts = Counter(r['status'] for r in detail)
    info = dict(purpose='functional',inputs=root.name,backend=stamp,lessons=len(family),files=len(files),queries=len(rows),status=counts,
                diagnostics=sum(x['diagnostics'] for x in stats))
    folder.mkdir(parents=True,exist_ok=False)
    write_csv(folder/'queries.csv',detail,list(detail[0]))
    write_csv(folder/'files.csv',stats,['lesson','file','diagnostics','queries',*sorted(counts)])
    (folder/'inputs.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
    (folder/'coverage.json').write_text(json.dumps(info,indent=2),encoding='utf8')
    print(json.dumps(info))
    return int(any(r.state in ('fail','error') for r in rows) or info['diagnostics']>0)


if __name__=='__main__':
    try:
        sys.exit(main())
    except (ValueError,OSError,RuntimeError) as error:
        print(error,file=sys.stderr)
        sys.exit(2)
