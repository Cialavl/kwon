"""Read the existing STL F12 artifacts, including the compressed main results."""
from collections import Counter
import csv
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

from f12_history import Reading,targets
import run_version

BUILD = Path(__file__).resolve().parents[1]/'build'/'mkvoc_type_probe'
ROOT = BUILD/'stdlib-f12'/'native'
DATABASE = BUILD/'f12-history'/'verified.sqlite3'
SUITE = 'msvc-stl-cxx23'
EXTRA = ('review.csv','followup.csv','expressions.csv','rechecked.csv')


@lru_cache(maxsize=4096)
def normal(p):
    return p.replace('\\','/').casefold()


def value(cell):
    return targets((normal(p),int(i),int(j)) for item in cell.split(' | ') if item
                   for p,i,j in (item.rsplit(':',2),))


def sdk_context(root):
    manifest = json.loads((root/'manifest.json').read_bytes())
    digest = hashlib.sha256()
    for info in sorted(manifest['files'],key=lambda m:m['path']):
        path = Path(info['path'])
        stat = path.stat()
        if (stat.st_size,stat.st_mtime_ns)!=(info['size'],info['time']):
            raise ValueError('Header differs from the recorded manifest: '+str(path))
        digest.update(normal(str(path)).encode())
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return json.dumps(dict(schema=1,mode='c++23',vc=manifest['vc'],sdk=digest.hexdigest()),sort_keys=True)


def reports(path):
    with path.open('r',encoding='utf-8-sig',newline='') as file:
        for row in csv.DictReader(file):
            yield (normal(row['file']),int(row['line']),int(row['column']),
                   row.get('token') or row['word']),row


def stl_stamp(root, *, save=True):
    manifest = json.loads((root/'manifest.json').read_bytes())
    refs = hashlib.sha256()
    for item in manifest['files']:
        refs.update(bytes.fromhex(run_version.file_id(root/'reviewed'/item['name'])))
    data = dict(context=json.loads(sdk_context(root)), reference=refs.hexdigest(),
                scope='full', protocol='stl-reviewed-v1')
    return run_version.measurement(SUITE,data,backend=backend_digest(),save=save)


def supplemental(folder,*,raw=False):
    readings = {}
    counts = Counter()
    for part in sorted(folder.glob('[0-9]*.json')):
        rec = json.loads(part.read_bytes())
        p = normal(rec['path'])
        for l,c,w,kind,status,hits in rec['rows']:
            key = (p,l+1,c+1,w)
            if key in readings:
                raise ValueError('Repeated query '+str(key))
            counts[status] += 1
            if status=='error':
                readings[key] = Reading(key,'','','error',str(hits))
                continue
            if status!=('has_location' if hits else 'no_location'):
                raise ValueError('Invalid result at '+str(key))
            actual = targets((normal(d),i+1,j+1) for d,i,j in hits)
            readings[key] = Reading(key,actual,'','unknown',kind)

    if not counts or counts!=json.loads((folder/'summary.json').read_bytes())['queried']:
        raise ValueError('Missing supplemental data for '+folder.name)
    if raw:
        return readings
    for filename in EXTRA:
        report = folder/filename
        if not report.exists():
            continue
        seen = set()
        for key,row in reports(report):
            if key not in readings or key in seen:
                raise ValueError('Unknown or duplicate review '+str(key))
            seen.add(key)
            sample = readings[key]
            if sample.state=='error':
                continue
            actual = value(row['new'] if filename=='expressions.csv' else row['current'])
            if actual!=sample.actual:
                raise ValueError('Stale report '+str(report)+' '+str(key))
            if filename=='review.csv':
                basis = row['reference']
                if not basis:
                    continue
                label = dict(instantiated='holdout',symbol='assert',spelling='spelling')[basis]
                ref = value(row[label])
                status = row['status']
                state = {'equal':'pass','same_declaration':'equivalent','same_typedef':'equivalent',
                         'only_unary':'equivalent'}.get(status,'fail')
                basis += '/'+status
            elif filename=='followup.csv':
                # The frozen disagreements are retained even when a later
                # compiler run can explain the chosen overload.
                if sample.state!='unknown' or row['group']=='difference' or not row['evidence']:
                    continue
                basis = row['evidence']
                ref = value(row[basis])
                state = 'pass' if row['relation']=='exact' else 'review'
                basis = 'followup/'+basis+'/'+row['relation']
            else:
                if filename=='rechecked.csv' and row['group']=='old_difference':
                    continue
                ref = value(row['union'])
                if not ref:
                    continue
                field = 'status' if filename=='expressions.csv' else 'union_relation'
                state = 'pass' if row[field]=='exact' else 'review'
                basis = report.stem+'/'+row[field]
            if not ref or (state=='pass' and actual!=ref):
                raise ValueError('Invalid reference '+str(key))
            readings[key] = Reading(key,actual,ref,state,basis)
        if filename=='review.csv' and len(seen)!=len(readings):
            raise ValueError('Audit does not cover all supplemental queries')
    return readings


def named_points(points,paths):
    return targets((paths[k],i+1,j+1) for k,i,j in points)


class Artifacts:
    def __init__(self,root=ROOT):
        self.root = root
        self.manifest = json.loads((root/'manifest.json').read_bytes())
        self.context = sdk_context(root)
        self.refs = {}
        self.main_digest = hashlib.sha256()
        for item in self.manifest['files']:
            name = item['name']
            raw = (root/'reviewed'/name).read_bytes()
            self.main_digest.update(hashlib.sha256(raw).digest())
            ref = json.loads(raw)
            p = normal(ref['path'])
            if p!=normal(item['path']):
                raise ValueError('Wrong reference input '+name)
            paths = list(map(normal,ref['paths']))
            cases = []
            counts = Counter()
            for l,c,w,k,points in ref['rows']:
                expected = named_points(points,paths)
                cases.append((Reading((p,l+1,c+1,w),expected,expected,'pass','main/'+k),k))
                counts[k] += 1
            self.refs[name] = (p,paths,cases,counts,hashlib.sha256(raw).hexdigest())

    def main(self,folder,archive):
        totals = Counter()
        for name,(p,paths,cases,counts,digest) in self.refs.items():
            data = json.loads((folder/name).read_bytes())
            if normal(data['path'])!=p or list(map(normal,data['paths'][:len(paths)]))!=paths:
                raise ValueError('Reference path table changed in '+name)
            if data.get('reference_sha256')!=digest and (not archive or 'reference_sha256' in data):
                raise ValueError('Missing or changed reviewed reference in '+name)
            if data.get('scope','full')!='full':
                raise ValueError('Partial main file '+name)
            statuses = Counter()
            for group,states in data['checks'].items():
                for label,n in states.items():
                    statuses[group,label] = n
                    totals[group,label] += n
            if Counter({k:sum(v.values()) for k,v in data['checks'].items()})!=counts:
                raise ValueError('Incomplete main results for '+name)
            changed = {(l+1,c+1,w):(k,expected,actual,status)
                       for l,c,w,k,expected,actual,status in data['differences']}
            if len(changed)!=len(data['differences']):
                raise ValueError('Duplicate difference in '+name)
            all_paths = list(map(normal,data['paths']))
            for item,group in cases:
                delta = changed.pop(item.key[1:],None)
                if not delta:
                    statuses[group,'match'] -= 1
                    yield item
                    continue
                k,expect,actual,status = delta
                if k!=group or named_points(expect,paths)!=item.expected or status=='match':
                    raise ValueError('Wrong expected target '+str(item.key))
                statuses[k,status] -= 1
                yield Reading(item.key,named_points(actual,all_paths),item.expected,
                              'error' if status=='error' else 'fail',item.evidence+'/'+status)
            if changed or any(statuses.values()) or (data['errors'] and not any(
                    states.get('error') for states in data['checks'].values())):
                raise ValueError('Inconsistent main results for '+name)
        main = json.loads((folder/'counts.json').read_bytes())
        if main['files']!=len(self.refs) or totals!=Counter({
                (k,s):n for k,v in main['results'].items() for s,n in v.items()}):
            raise ValueError('Incomplete main file totals')

    def ingest(self,store,name,*,archive=False):
        folder = self.root/name
        primary = self.root/(name+'-main')
        complete = primary.is_dir()
        if not complete and not archive:
            raise ValueError('Missing main test directory')
        if archive and not re.fullmatch(r'round(?:[1-9]|1\d|2[0-4])',name):
            raise ValueError('Only original rounds 1-24 can be imported as history')
        supplement = supplemental(folder)
        def rows():
            if complete:
                yield from self.main(primary,archive)
            yield from supplement.values()
        info = dict(artifacts=str(folder),reference=self.main_digest.hexdigest(),
                    reports=[n for n in EXTRA if (folder/n).exists()],supplement=len(supplement))
        if not archive:
            if len(info['reports'])!=len(EXTRA):
                raise ValueError('Incomplete live audit. Run all STL checks first.')
            info['backend'] = backend_digest()
            main = json.loads((primary/'counts.json').read_bytes())
            secondary = json.loads((folder/'summary.json').read_bytes())
            if (not main.get('complete') or main.get('backend')!=info['backend']
                    or secondary.get('backend')!=info['backend']):
                raise ValueError('Run requires two complete measurements using the same current backend')
            if main.get('version') or secondary.get('version'):
                if not main.get('version') or not secondary.get('version'):
                    raise ValueError('Cannot pair a legacy result with a versioned measurement')
                run_version.same_run(main['version'],secondary['version'])
                run_version.same_run(main['version'],stl_stamp(self.root,save=False))
                if (main['version']['data']['reference']!=info['reference']
                        or main['version']['data']['context']!=json.loads(self.context)):
                    raise ValueError('Reference or SDK changed during import')
                info['version'] = run_version.for_suite(main['version'],store.suite)
            elif self.root==ROOT:
                raise ValueError('No version metadata for live import. Keep old results as history.')
        return store.record(name,rows(),archive=archive,complete=complete,info=info)

    def failed(self,store,name,error):
        """Keep finished measurements when a downstream audit rejects a run."""
        folder = self.root/name
        primary = self.root/(name+'-main')
        def rows():
            if (primary/'counts.json').exists():
                yield from self.main(primary,False)
            if (folder/'summary.json').exists():
                yield from supplemental(folder,raw=True).values()
        info={'error':str(error),'artifacts':str(folder)}
        portions=[]
        for summary in (primary/'counts.json',folder/'summary.json'):
            if summary.exists():
                stamp=json.loads(summary.read_bytes()).get('version')
                portions.append(stamp)
                if stamp:
                    run_version.validate(stamp)
                    info.setdefault('partial_versions',{})[summary.name]=stamp
        if portions and all(portions) and len({(s['program_id'],s['data_id']) for s in portions})==1:
            info['version']=run_version.for_suite(portions[0],store.suite)
        return store.record(name,rows(),complete=False,info=info)


def backend_digest():
    h = hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob('*.py')):
        h.update(path.name.encode()+hashlib.sha256(path.read_bytes()).digest())
    for name in ['members.json','models.json','dependent.json','paths.json','native.json','trees.json','checked-bodies.json',
                 'additional-types.json','additional-bodies.json','additional-checked.json']:
        path = BUILD/'voc-f12'/'sdk'/name
        if path.is_file():
            h.update(name.encode()+hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()
