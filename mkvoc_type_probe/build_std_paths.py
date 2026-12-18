"""Reusable per-type bindings for SDK template families, without benchmark inputs."""
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import hashlib
import json

from build_std_headers import FOLDER,PCH,HEADER
from build_std_instances import witness,SAMPLE
from build_std_witness import export

ROOT = FOLDER/'paths'
SOURCES = ('library_paths.cpp','dependent.cpp','containers.cpp','policies.cpp','formatters.cpp','storage.cpp')
OPERATIONS = ('operators.cpp','adaptors.cpp','ownership.cpp','mutations.cpp')
EXTENDED = ('streams.cpp','concurrency.cpp','node_storage.cpp','range_members.cpp','value_members.cpp')
INDEX = FOLDER/'paths.json'
PROFILES = [('int','char'),('unsigned long','wchar_t')]


def prepare():
    generate(PROFILES,ROOT,INDEX,samples=SOURCES+OPERATIONS)


def collect(task):
    name,element,char,fresh,folder = task
    sample = SAMPLE.with_name(name)
    key = hashlib.sha256(sample.read_bytes()+b'sdk-types-v2'+
                         Path(__file__).with_name('build_std_instances.py').read_bytes()+
                         str((PCH.stat().st_mtime_ns,element,char,fresh)).encode()).hexdigest()
    part = folder/(name+'-'+element.replace(' ','_')+'-'+char+'.json')
    if part.is_file() and json.loads(part.read_bytes())['key']==key:
        return part
    unit = HEADER.read_text(encoding='utf8') if fresh else None
    data = witness(element,char,fresh=unit,sample=sample,include_types=True)
    tmp = part.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(key=key,rows=export(data))),encoding='utf8')
    tmp.replace(part)
    print(name,element,char,len(data),flush=True)
    return part


def generate(profiles,folder,output,*,fresh=False,samples=SOURCES):
    folder.mkdir(exist_ok=True,parents=True)
    records = defaultdict(set)
    tasks = [(name,el,ch,fresh,folder) for el,ch in profiles for name in samples]
    revision = PCH.stat().st_mtime_ns
    with ProcessPoolExecutor(max_workers=3) as pool:
        for path in pool.map(collect,tasks):
            for p,l,c,w,hits in json.loads(path.read_bytes())['rows']:
                records[p,l,c,w].update(tuple(hit) for hit in hits)
    if PCH.stat().st_mtime_ns!=revision:
        raise RuntimeError('SDK index changed during generation')
    tmp = output.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(pch=revision,profiles=profiles,
        rows=[[*s,sorted(hs)] for s,hs in sorted(records.items())])),encoding='utf8')
    tmp.replace(output)
    print(output,len(records))


if __name__=='__main__':
    prepare()
