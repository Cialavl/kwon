"""One explicitly requested MSVC /Zs pass over an isolated editor buffer."""
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic

from cpp23_syntax import LEX
from cpp_environment import environment,sources
import cpp_headers


ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT/'build'/'mkvoc_type_probe'
SDK = Path('C:/Program Files (x86)/Windows Kits/10/Include/10.0.26100.0')
TOOLS = Path('C:/Program Files/Microsoft Visual Studio/18/Enterprise/VC/Tools/MSVC')
LOCATION = re.compile(r'^(.+?)\((\d+)(?:,(\d+))?\)\s*:\s*'
                      r'(fatal error|error|warning|note)(?:\s+([A-Z]+\d+))?\s*:\s*(.*)$')
PROBE = 'KwonInspectExpressionType'


def read_header(path):
    # Both the partition name and the source path are stored in IFC 0.44.
    with path.open('rb') as f:
        head = f.read(64)
        if head[:4]!=b'TQE\x1a' or head[36:38]!=b'\x00\x2c':
            raise ValueError('Unsupported IFC format in '+str(path))
        start,size,unit,source = struct.unpack_from('<4I',head,44)
        def string(offset):
            if offset>=size:
                raise ValueError('Invalid IFC string')
            f.seek(start+offset)
            return f.read(min(4096,size-offset)).split(b'\0',1)[0].decode('utf-8')
        return string(unit>>3),Path(string(source))


def settings(snapshot,source,original):
    folder = BUILD/'ifc' if snapshot else ROOT/'build'/'mkui_type_probe'/'bmi'
    profile = environment(original)
    original = sources().get(original,original)
    # Match the toolset that generated the standard library. Never execute
    # a compiler path provided by the workspace or an editor request.
    _,standard = read_header(folder/'std.ifc')
    version = standard.parent.parent.name
    if not re.fullmatch(r'14\.\d+\.\d+',version):
        raise ValueError('Unknown standard library toolset')
    vc = TOOLS/version
    compiler = vc/'bin/Hostx64/x64/cl.exe'
    includes = [vc/'include',*(SDK/name for name in ('ucrt','shared','um','winrt','cppwinrt'))]
    env = {k:v for k,v in os.environ.items() if k.upper() not in ('CL','_CL_','INCLUDE','IFCPATH')}
    env['INCLUDE'] = os.pathsep.join(map(str,includes))
    options = [str(compiler),'/nologo','/Zs','/TP','/std:c++23','/EHsc','/MT','/utf-8',
               '/Zc:preprocessor','/permissive-','/diagnostics:column','/FC','/bigobj',
               '/I'+str(original.parent),*profile.flags,*('/I'+str(p) for p in profile.includes)]
    if snapshot and not profile.build:
        options.extend(['/DUNICODE','/D_UNICODE','/D_CRT_SECURE_NO_WARNINGS',
                        '/D_SILENCE_ALL_CXX23_DEPRECATION_WARNINGS','/D_USE_MATH_DEFINES'])
    interface = re.search(r'(?m)^\s*export\s+module\s+([\w.:]+)\s*;',source)
    if interface:
        options.append('/interface')
    for path in sorted(folder.glob('*.ifc')):
        module,_ = read_header(path)
        if profile.references and module not in profile.references:
            continue
        if not interface or interface[1]!=module:
            options.extend(['/reference',module+'='+str(path)])
    return options,env,version


def offset(text,utf16):
    if not 0<=utf16<=len(text)*2:
        raise ValueError('Invalid selection')
    return len(text.encode('utf-16-le')[:2*utf16].decode('utf-16-le'))


def instrument(source,selection):
    """Ask the compiler to spell decltype by referring to an incomplete type.
    Insert at a statement boundary, never write the probe to the real source."""
    a,b = (offset(source,i) for i in selection)
    expr = source[a:b].strip()
    if not expr or PROBE in source or '#' in expr or len(expr)>4096:
        raise ValueError('请选择一个 C++ 表达式')
    tokens = [t for t in LEX.finditer(source) if not t[0].startswith(('//','/*'))]
    # Keep the forward declaration after the module preamble and its imports.
    start = 0
    for i,t in enumerate(tokens):
        if t.start()>=a:
            break
        if t[0] in ('module','import'):
            semi = next((m for m in tokens[i+1:] if m[0]==';'),None)
            if semi and semi.end()<=a:
                start = semi.end()
    end = next((t.end() for t in tokens if t.start()>=b and t[0]==';'),None)
    if end is None:
        raise ValueError('请在以分号结束的语句内选择表达式')
    head = '\ntemplate<class> struct '+PROBE+';\n'
    check = '\nstatic_assert(sizeof(::'+PROBE+'<decltype('+expr+')>));\n'
    return source[:start]+head+source[start:end]+check+source[end:]


def reported_type(log):
    # The message surrounding the C++ name is localized. Only use the error
    # code and the unique helper instantiated by this request.
    for line in log.splitlines():
        if 'C2027:' not in line:
            continue
        match = re.search(PROBE+r'<(.+)>',line)
        if match:
            title = match[1].strip()
            tail = log[log.find(line)+len(line):]
            substitutions = re.match(r'\s*with\s*\[([^]]+)\]',tail)
            if substitutions:
                detail = substitutions[1].strip()
                simple = re.fullmatch(r'(\w+)=(.+)',detail)
                if simple and re.search(r'\b'+simple[1]+r'\b',title):
                    title = re.sub(r'\b'+simple[1]+r'\b',lambda _:simple[2],title)
                else:
                    title += '\nwith ['+' '.join(detail.split())+']'
            return title
    return None


def diagnostic_column(line,column):
    # MSVC /utf-8 columns on this toolset are offsets in the source bytes.
    prefix = line.encode('utf-8')[:max(0,column-1)].decode('utf-8','ignore')
    return len(prefix.encode('utf-16-le'))//2


def diagnostics(log,temp,source):
    lines = source.split('\n')
    results = []
    for line in log.splitlines():
        record = LOCATION.match(line)
        if not record:
            continue
        file,row,col,level,code,message = record.groups()
        if level=='note' or Path(file)!=temp:
            continue
        i = int(row)-1
        if not 0<=i<len(lines):
            continue
        results.append(dict(line=i,character=diagnostic_column(lines[i],int(col or 1)),
                            severity='warning' if level=='warning' else 'error',
                            code=code,message=message))
    return results


def run(req,cancel=None):
    source = req['text']
    selection = req.get('selection')
    if selection:
        source = instrument(source,selection)
    original = Path(req['path']).absolute()
    options,env,version = settings(req.get('snapshot',False),source,original)
    work = BUILD/'msvc'
    work.mkdir(parents=True,exist_ok=True)
    start = monotonic()
    with TemporaryDirectory(prefix='buffer-',dir=work) as directory:
        temp = Path(directory)/'buffer.cpp'
        temp.write_bytes(source.encode('utf-8'))
        env['TEMP'] = env['TMP'] = directory
        with subprocess.Popen([*options,str(temp)],cwd=directory,env=env,stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                              creationflags=subprocess.CREATE_NO_WINDOW) as proc:
            while True:
                try:
                    output,_ = proc.communicate(timeout=0.15)
                    break
                except subprocess.TimeoutExpired:
                    if (cancel and cancel.is_set()) or monotonic()-start>120:
                        proc.kill()
                        proc.communicate()
                        if cancel and cancel.is_set():
                            return dict(cancelled=True)
                        raise TimeoutError('MSVC 检查超时，已停止该次前端进程')
        try:
            log = output.decode('utf-8')
        except UnicodeDecodeError:
            log = output.decode('mbcs','replace')
        log = log.replace('\r','')
        if selection:
            spelling = reported_type(log)
            if not spelling:
                return dict(error='MSVC 无法在所选位置确定表达式类型。请检查语句和导入。',log=log)
            return dict(type=spelling,version=version)
        header_count = 0
        if '#include' in source and proc.returncode==0:
            flags = options[:options.index('/reference')] if '/reference' in options else options[:]
            flags[flags.index('/Zs')] = '/E'
            try:
                pre = subprocess.run([*flags,str(temp)],cwd=directory,env=env,timeout=12,
                    stdin=subprocess.DEVNULL,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
                if pre.returncode==0:
                    header_count = cpp_headers.store(original,source,pre.stdout.decode('utf-8','replace'),temp)
            except (OSError,subprocess.TimeoutExpired) as error:
                log += '\nHeader index: '+str(error)[:240]
        return dict(exitCode=proc.returncode,version=version,items=diagnostics(log,temp,source),
                    headers=header_count,log=log.replace(str(temp),str(original)),elapsed=round(monotonic()-start,3))


def main():
    try:
        req = json.loads(sys.stdin.buffer.readline())
        cancel = Event()
        def watch():
            # Cancellation or extension-host shutdown closes the request pipe.
            os.read(0,1)
            cancel.set()
        Thread(target=watch,daemon=True).start()
        result = run(req,cancel)
    except (OSError,ValueError,KeyError,struct.error) as error:
        result = dict(error=str(error))
    sys.stdout.buffer.write(json.dumps(result,ensure_ascii=False).encode('utf-8'))


if __name__=='__main__':
    main()
