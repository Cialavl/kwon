"""Link isolated successful COFF units into one map-backed, static-only PE."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import re
import shutil
import struct
import subprocess

from corpus import OUT,FIXED,put,read,samples,write
from native import CL,LINK,ENV,FLAGS,PROFILE,NATIVE


ISOLATED = OUT/'isolated'
ENTRY = FIXED/'entry.cpp'
COPY = Path(shutil.which('llvm-objcopy.exe'))
IMAGE = OUT/'kwon-cppreference.exe'
MAP = IMAGE.with_suffix('.map')


def run(args):
    proc = subprocess.run(args,cwd=OUT,env=ENV,stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        log = proc.stdout.decode('utf8')
    except UnicodeError:
        log = proc.stdout.decode('mbcs','replace')
    return proc.returncode,log


def definitions(data):
    # MSVC /bigobj uses a 56-byte header, 40-byte section headers and
    # 20-byte symbols. Strong definitions are private to each example.
    # Leave COMDATs, imports, CRT references and auxiliary records intact.
    if data[:8]!=bytes.fromhex('0000ffff02006486'):
        raise ValueError('Expected AMD64 COFF bigobj from MSVC')
    sections,offset,count = struct.unpack_from('<III',data,44)
    strings = offset+20*count
    comdat = [False]+[bool(data[56+40*i+37] & 0x10) for i in range(sections)]
    i = 0
    while i<count:
        pos = offset+i*20
        i += data[pos+19]+1
        if data[pos+18]!=2:
            continue
        section = struct.unpack_from('<i',data,pos+12)[0]
        if section<=0 or comdat[section]:
            continue
        name = data[pos:pos+8]
        if name[:4]==b'\0'*4:
            start = strings+struct.unpack_from('<I',data,pos+4)[0]
            name = data[start:data.index(b'\0',start)]
        yield name.rstrip(b'\0')


def isolate(key):
    src = NATIVE/(key+'.obj')
    dst = ISOLATED/src.name
    metadata = dst.with_suffix('.json')
    data = src.read_bytes()
    digest = sha256(data).hexdigest()
    if metadata.exists():
        prior = read(metadata)
        if prior['digest']==digest and (OUT/prior['file']).exists():
            return key,prior
    names = list(dict.fromkeys(definitions(data)))
    mapping = {name:('kwon_'+key+('_main' if name==b'main' else f'_s{i}'))
               for i,name in enumerate(names)}
    if mapping:
        flags = ['--redefine-sym='+name.decode('utf8')+'='+new for name,new in mapping.items()]
        status,log = run([COPY,*flags,src,dst])
        if status:
            raise RuntimeError(f'COFF symbol isolation failed for {key}: {log[:700]}')
    record = dict(digest=digest,file=(dst if mapping else src).relative_to(OUT).as_posix(),
                  entry=mapping.get(b'main'),renamed=len(names))
    write(metadata,record)
    return key,record


def link():
    ISOLATED.mkdir(exist_ok=True)
    keys = []
    for key,row in samples().items():
        report = read(NATIVE/(key+'.json'))
        if report['sha256']!=row['sha256'] or report['profile']!=PROFILE:
            raise ValueError('Stale compile result '+key)
        if report['status']=='compiled':
            keys.append(key)
    with ThreadPoolExecutor(max_workers=6) as pool:
        units = dict(pool.map(isolate,keys))
    print('Isolated',len(units),'objects,',sum(bool(r['entry']) for r in units.values()),'programs',flush=True)
    obj = ISOLATED/'entry.obj'
    if not obj.exists() or obj.stat().st_mtime_ns<ENTRY.stat().st_mtime_ns:
        status,log = run([CL,*FLAGS,'/Fo'+str(obj),ENTRY])
        if status:
            raise RuntimeError(log)
    excluded = {}
    flags = ['/nologo','/incremental:no','/subsystem:console','/machine:x64',
             '/entry:kwon_reference_entry','/include:mainCRTStartup','/opt:noref,noicf','/out:'+IMAGE.name,
             '/map:'+MAP.name,'kernel32.lib','vcruntime.lib','ucrt.lib','msvcprt.lib',
             'msvcrt.lib','oldnames.lib','isolated/entry.obj']
    fingerprint = sha256(repr((PROFILE,flags,units,sha256(obj.read_bytes()).hexdigest(),
                               LINK.stat().st_mtime_ns,COPY.stat().st_mtime_ns)).encode()).hexdigest()
    record = OUT/'linked.json'
    if record.exists() and IMAGE.exists() and MAP.exists():
        last = read(record)
        if (last.get('fingerprint')==fingerprint and last['sha256']==sha256(IMAGE.read_bytes()).hexdigest()
                and last['mapHash']==sha256(MAP.read_bytes()).hexdigest()):
            print('Link inputs and output unchanged')
            return
    while True:
        inputs = [r['file'] for k,r in units.items() if k not in excluded]
        rsp = OUT/'link.rsp'
        put(rsp,('\n'.join([*flags,*inputs])+'\n').encode('ascii'))
        status,log = run([LINK,'@link.rsp'])
        put(OUT/f'link-{len(excluded)}.log',log.encode('utf8'))
        if not status:
            break
        # Examples with declarations but no definitions are valid compile
        # inputs. Record each unresolved reference rather than forcing a link.
        missing = {}
        for line in log.splitlines():
            hit = re.search(r'(ex_[0-9a-f]{16})\.obj\b.*\bLNK(?:2001|2019)\b',line)
            if hit and hit[1] in units and hit[1] not in excluded:
                missing.setdefault(hit[1],[]).append(line[:400])
        if (not missing or len(missing)>len(keys)//10 or
                re.search(r'\bLNK(?:2005|1169|1104|1112)\b|\.lib\(.*?\).*error LNK',log)):
            raise RuntimeError(log[-1500:])
        excluded.update(missing)
        print('Unresolved in',len(missing),'additional examples',flush=True)
    entries = {r['entry'] for k,r in units.items() if k not in excluded and r['entry']}
    observed = set(re.findall(rb'\bkwon_ex_[0-9a-f]{16}_main\b',MAP.read_bytes()))
    if entries!={x.decode('ascii') for x in observed}:
        raise ValueError('Program symbols disagree with linker map')
    write(record,dict(objects=units,excluded=excluded,linked=len(inputs),fingerprint=fingerprint,
                                 mapHash=sha256(MAP.read_bytes()).hexdigest(),
                                 entries=len(entries),image=IMAGE.name,
                                 sha256=sha256(IMAGE.read_bytes()).hexdigest()))
    print('Map confirms',len(entries),'programs,',len(inputs),'link inputs,',IMAGE.stat().st_size,'bytes')


if __name__=='__main__':
    link()
