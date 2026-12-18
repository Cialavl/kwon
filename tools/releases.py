"""Relate one immutable test edition to the VSIX, local engine and suite identities.

This command never launches an editor or an analysis. A plan does not confer a pass.
"""
import argparse
import hashlib
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
from zipfile import ZipFile

import versions
from versions import ROOT, ver

HOME = ROOT / 'build/versions'
DB = HOME / 'releases.sqlite3'


def components(manifest):
    groups = {}
    for name, checksum in manifest.items():
        short = name.removeprefix('mkvoc_type_probe/')
        if short.startswith('vscode/'):
            continue  # Computed from the exact VSIX below.
        if name.startswith(('tools/', 'tests/')) or short.startswith(('benchmarks/', 'host_tests/', 'cppreference/', 'sdk_samples/')):
            area = 'harness'
        elif name == 'third_party/lock.json':
            area = 'dependencies'
        elif name.startswith(('mkui_type_probe/', 'mkvoc_type_probe/')):
            area = 'backend'
        else:
            area = 'native'
        groups.setdefault(area, {})[name] = checksum
    return {area: ver.digest(files) for area,files in groups.items()}


def bundle(vsix, snapshot, runtime, sdk):
    with ZipFile(HOME/'sources'/(snapshot+'.zip')) as archive:
        manifest = json.loads(archive.read('MANIFEST.json'))
        if ver.digest(manifest) != snapshot:
            raise ValueError('Wrong archive')
    parts = components(manifest)
    vsix_digest = ver.file_id(vsix)
    native = {}
    receipt = HOME/'native'/(vsix_digest+'.json')
    if receipt.exists():
        data = json.loads(receipt.read_bytes())
        if data['source'] != snapshot:
            raise ValueError('Native build and source snapshot differ')
        native = data['files']
    with ZipFile(vsix) as z:
        inner = {}
        for path in z.namelist():
            if not path.startswith('extension/') or path.endswith('/'):
                continue
            key = path.removeprefix('extension/')
            if key in inner:
                raise ValueError('Duplicate entry ' + path)
            raw = z.read(path)
            if key.lower() == 'readme.md':
                continue
            expected_hash = native.get(key) if key.startswith('native/') else manifest.get('mkvoc_type_probe/vscode/'+key)
            if expected_hash != hashlib.sha256(raw).hexdigest():
                raise ValueError('VSIX differs from source snapshot at ' + path)
            inner[key] = hashlib.sha256(raw).hexdigest()
        expected = {p.removeprefix('mkvoc_type_probe/vscode/') for p in manifest if p.startswith('mkvoc_type_probe/vscode/')}
        if set(inner) != expected | set(native):
            raise ValueError('Incomplete extension payload')
        meta = json.loads(z.read('extension/package.json'))
    plugin = dict(name=meta['publisher']+'.'+meta['name'], version=meta.pop('version'),
                  vsix_sha256=vsix_digest)
    if native:
        parts['clangd'] = ver.digest({k:inner.pop(k) for k in native})
    inner['package.json'] = ver.digest(meta)
    for area, names in [('background', ['background.js','backgroundImages.js','themes/tide.json']),
                        ('entry', ['extension.js','frontend.js','navigationTabs.js'])]:
        parts[area] = ver.digest({k:inner.pop(k) for k in names if k in inner})
    parts['other_extension'] = ver.digest(inner)
    parts['runtime'] = ver.digest(runtime)
    parts['sdk_models_and_python'] = sdk
    engine = ver.digest({k:parts[k] for k in ('backend','runtime','sdk_models_and_python','clangd') if k in parts})
    return dict(format=1, plugin=plugin, source=snapshot, engine=engine, components=parts)


def test_edition(args):
    if not args.measure:
        raise ValueError('A test edition requires measured suites')
    rows = list(versions.inventory())
    observed = []
    sources, runtimes = set(), {}
    sdk = None
    for item in args.measure:
        suite, label = item.split('=',1)
        row = versions.select([r for r in rows if r['suite']==suite], label)
        v = row['version']
        if not v or row['state'] == 'started':
            raise ValueError('Missing or unfinished measurement: ' + label)
        program = v['program']
        sources.add(program['source'])
        runtimes[ver.digest(program['runtime'])] = program['runtime']
        if suite == 'msvc-stl-cxx23':
            sdk = program['backend']
        observed.append(dict(suite=suite,label=label,program_id=v['program_id'],data_id=v['data_id'],
                             state=row['state'],engine=program['engine']))
    if len(sources)!=1 or len(runtimes)!=1 or len(set(args.measure))!=len(observed):
        raise ValueError('Mixed snapshots, runtimes or duplicate measurements')
    artifact = bundle(args.vsix, sources.pop(), next(iter(runtimes.values())), sdk)
    files = {str(path.resolve().relative_to(ROOT).as_posix()):ver.file_id(path) for path in args.evidence}
    return dict(test_version=args.edition, artifact=artifact, measurements=observed, evidence=files)


def plan(test, production, supplied):
    old = test['artifact']
    a,b = old['components'],production['components']
    changed = sorted(k for k in a.keys()|b.keys() if a.get(k)!=b.get(k))
    needs = set()
    if old['engine']!=production['engine'] or 'native' in changed:
        needs.update(['engine-full', 'host-navigation'])
    if 'dependencies' in changed:
        needs.add('review-dependency-impact')
    if 'harness' in changed:
        needs.add('review-harness-impact')
    if 'background' in changed:
        needs.add('host-background')
    if 'entry' in changed:
        needs.update(['host-navigation','workspace-modules','msvc-frontend'])
    if 'other_extension' in changed:
        needs.add('host-full')
    if old['plugin']!=production['plugin']:
        needs.add('package-activation')
    suites = {}
    for row in test['measurements']:
        key = row['suite']+'='+row['label']
        data = supplied.get(key)
        if key in supplied and data != row['data_id']:
            status = 'new-input'
            needs.add('measure:'+key)
        elif 'engine-full' in needs:
            status = 'recheck-engine'
        elif row['state']!='complete':
            status = 'partial-review-only'
        elif not data:
            status = 'historical-only-input-unchecked'
        elif {'review-harness-impact','review-dependency-impact'} & needs:
            status = 'review-before-reuse'
        else:
            status = 'reuse-recorded-observation'
        suites[key] = status
    if supplied.keys()-suites.keys():
        raise ValueError('Unknown suite/label in data map')
    return dict(based_on=test['test_version'],production=production,changed=changed,
                suggested_checks=sorted(needs),observations=suites,executed_tests=[])


def record(db,kind,key,value):
    raw=ver.encoded(value).decode()
    with db:
        db.execute('create table if not exists registry(kind text,key text,plugin text,sha256 text,payload text,'
                   'primary key(kind,key)) without rowid')
        artifact = value.get('artifact') or value['production']
        db.execute('insert into registry values(?,?,?,?,?) on conflict(kind,key) do nothing',
                   (kind,key,artifact['plugin']['version'],ver.digest(value),raw))
        if lookup(db,kind,key)!=value:
            raise ValueError('Immutable ID already has another result. Choose a new ID.')


def lookup(db,kind,key):
    row = db.execute('select sha256,payload from registry where kind=? and key=?',(kind,key)).fetchone()
    if not row or ver.digest(json.loads(row[1])) != row[0]:
        raise ValueError('Missing or damaged entry: '+key)
    return json.loads(row[1])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest='action',required=True)
    test = sub.add_parser('test')
    test.add_argument('edition')
    test.add_argument('vsix',type=Path)
    test.add_argument('--measure',action='append',required=True,metavar='suite=label')
    test.add_argument('--evidence',action='append',type=Path,default=[])
    prod = sub.add_parser('plan')
    prod.add_argument('edition')
    prod.add_argument('vsix',type=Path)
    prod.add_argument('--data-map',type=Path,help='JSON mapping suite=label to a newly established data_id')
    prod.add_argument('--record',metavar='RELEASE')
    show = sub.add_parser('show')
    show.add_argument('identity',help='test edition, release ID or plugin version')
    args = cli.parse_args()
    if args.action=='test':
        value=test_edition(args)
        with closing(sqlite3.connect(DB)) as db:
            record(db,'test',args.edition,value)
    elif args.action=='plan':
        import stl_history
        with versions.readonly(DB) as db:
            reference=lookup(db,'test',args.edition)
        production=bundle(args.vsix,ver.snapshot(save=True)['source'],ver.runtime(ROOT),stl_history.backend_digest())
        supplied=json.loads(args.data_map.read_bytes()) if args.data_map else {}
        value=plan(reference,production,supplied)
        if args.record:
            with closing(sqlite3.connect(DB)) as db:
                record(db,'release',args.record,value)
    else:
        with versions.readonly(DB) as db:
            value={t+'/'+k:lookup(db,t,k) for t,k in db.execute(
                'select kind,key from registry where plugin=? or key=? order by kind,key',(args.identity,)*2)}
    print(json.dumps(value,ensure_ascii=False,indent=2))


if __name__ == '__main__':
    try:
        main()
    except (KeyError,ValueError,OSError,sqlite3.Error) as e:
        sys.exit(str(e))
