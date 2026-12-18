"""Extract all marked C++ source blocks, including non-runnable examples."""
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import re
import tarfile


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT/'build/cppreference'
FIXED = Path('C:/Cpp_Libs/llvm/cppreference-20250209')
ARCHIVE = OUT/'html-book-20250209.tar.xz'
SHA256 = 'ac50671a1f52d7f0ab0911d14450eb35e8c2f812edd0e426b2cd1e3d9db91d6f'
URL = 'https://github.com/PeterFeicht/cppreference-doc/releases/download/v20250209/'+ARCHIVE.name
BLOCK = re.compile(r'<div class="cpp source-cpp">\s*<pre\b[^>]*>(.*?)</pre>',re.S)
ORIGIN = re.compile(r'href="(https://en.cppreference.com/w/[^"]+)">Online version')
MAIN = re.compile(r'\bmain\s*\(')


def put(path,raw):
    path.parent.mkdir(parents=True,exist_ok=True)
    if not path.exists() or path.read_bytes()!=raw:
        tmp = path.with_suffix(path.suffix+'.tmp')
        tmp.write_bytes(raw)
        tmp.replace(path)


def write(path,data):
    put(path,json.dumps(data,ensure_ascii=False,indent=1).encode('utf8'))


def read(path):
    return json.loads(path.read_bytes())


def samples():
    return read(FIXED/'manifest.json')['samples']


def source(key):
    return FIXED/'src'/f'{key}.cpp'


def extract():
    # Use the pinned source set after removal of the download cache.
    if (FIXED/'manifest.json').is_file():
        manifest = read(FIXED/'manifest.json')
        if manifest['sha256']!=SHA256 or not manifest['samples']:
            raise ValueError('Unexpected cppreference manifest')
        for key,item in manifest['samples'].items():
            if sha256(source(key).read_bytes()).hexdigest()!=item['sha256']:
                raise ValueError('Changed example: '+key)
        return
    if sha256(ARCHIVE.read_bytes()).hexdigest()!=SHA256:
        raise ValueError('Unexpected cppreference archive')
    pages,unique = {},{}
    with tarfile.open(ARCHIVE,'r|xz') as archive:
        for member in archive:
            page = member.name.removeprefix('reference/en/')
            if not (member.isfile() and page.endswith('.html') and
                    (page.startswith('cpp/') or page=='cpp.html')):
                continue
            html = archive.extractfile(member).read().decode('utf8')
            origin = ORIGIN.search(html)
            url = unescape(origin[1]) if origin else 'https://en.cppreference.com/w/'+page[:-5]
            ids = []
            for index,m in enumerate(BLOCK.finditer(html),1):
                text = unescape(re.sub('<[^>]*>','',m[1]))
                text = re.sub(r'(?m)^[ \t\u00a0]+$','',text).replace('\r\n','\n')
                if not text.endswith('\n'):
                    text += '\n'
                raw = text.encode('utf8')
                digest = sha256(raw).hexdigest()
                key = 'ex_'+digest[:16]
                if key not in unique:
                    put(source(key),raw)
                    unique[key] = dict(sha256=digest,lines=len(text.splitlines()),
                                       mainHint=bool(MAIN.search(text)),sites=[])
                row = unique[key]
                if row['sha256']!=digest:
                    raise ValueError('Example key collision')
                row['sites'].append([page,index])
                ids.append(key)
            pages[page] = dict(url=url,ids=ids)
    info = dict(archive=URL,sha256=SHA256,attribution='cppreference.com contributors',
                pages=dict(sorted(pages.items())),samples=dict(sorted(unique.items())))
    write(FIXED/'manifest.json',info)
    print(len(pages),'pages,',sum(bool(p['ids']) for p in pages.values()),'with samples,',
          sum(len(r['sites']) for r in unique.values()),'blocks,',len(unique),'distinct,',
          sum(r['mainHint'] for r in unique.values()),'main hints')


if __name__=='__main__':
    extract()
