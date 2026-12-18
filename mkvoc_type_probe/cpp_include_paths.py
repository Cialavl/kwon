"""Recover ordered include directories from local build data, without running it."""
from functools import lru_cache
import json
import os
from pathlib import Path
import re


def revision(path):
    try:
        s=path.stat()
        return s.st_mtime_ns,s.st_size,s.st_ino
    except OSError:
        return None


def local(path):
    return (path.is_absolute() and not path.drive.startswith('\\\\') and
            not any(c in str(path) for c in '\n\r\0'))


def directory(folder,value):
    if not value or any(c in value for c in '\r\n\0$%'):return
    p=Path(os.path.abspath(folder/value.strip('"')))
    if local(p):return p


def expand_responses(args,folder,split,watch=None):
    """Response files are arguments only. Never load executables or compiler plugins."""
    active=set()
    remaining=4*1024*1024
    def expand(seq):
        nonlocal remaining
        for arg in seq:
            if not arg.startswith('@') or arg.lower().endswith('.modmap'):
                yield arg
                continue
            p=directory(folder,arg[1:])
            if not p or p in active or len(active)>=8:continue
            stamp=revision(p)
            if watch is not None:watch[p]=stamp
            if not stamp or stamp[1]>remaining:continue
            remaining-=stamp[1]
            try:
                data=p.read_bytes()
                text=data.decode('utf-16' if data.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig')
                if revision(p)!=stamp:continue
            except (OSError,UnicodeError):
                continue
            active.add(p)
            yield from expand(split(text))
            active.remove(p)
    return list(expand(args))


def vc_root(driver):
    if driver and local(driver):
        for p in driver.parents:
            if p.parent.name.casefold()=='msvc' and re.fullmatch(r'14\.\d+\.\d+',p.name):
                return p/'include'


@lru_cache(maxsize=12)
def configured(path,stamp):
    if not stamp or stamp[1]>32*1024*1024:return ()
    try:
        text=path.read_text(encoding='utf-8-sig',errors='replace')
    except OSError:
        return ()
    if path.suffix=='.cmake':
        m=re.search(r'(?m)^set\(CMAKE_CXX_IMPLICIT_INCLUDE_DIRECTORIES\s+"([^"\n]*)"\)',text)
        return (tuple(Path(p) for p in m[1].split(';') if p and local(Path(p))),) if m and m[1] else ()
    # CMake writes an indented sequence of quoted paths. Read just this field,
    # never evaluate tags, scripts, substitutions or commands in a workspace.
    groups=[]
    for m in re.finditer(r'(?m)^([ \t]*)ENV\{INCLUDE\}:[ \t]*\n((?:\1[ \t]+-[ \t]+[^\n]*\n?)+)',text):
        values=[]
        for line in m[2].splitlines():
            value=line.strip()[1:].strip()
            try:
                if value.startswith('"'):value=json.loads(value)
                elif value.startswith("'"):value=value.strip("'")
            except ValueError:
                values=[]
                break
            if value and local(Path(value)):values.append(Path(value))
        if values:groups.append(tuple(values))
    return tuple(dict.fromkeys(groups))


def installed_sdk():
    home=os.environ.get('WindowsSdkDir')
    if not home and os.name=='nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SOFTWARE\Microsoft\Windows Kits\Installed Roots') as k:
                home=winreg.QueryValueEx(k,'KitsRoot10')[0]
        except OSError:pass
    inc=Path(home or 'C:/Program Files (x86)/Windows Kits/10')/'Include'
    if not local(inc):return ()
    version=os.environ.get('WindowsSDKVersion','').strip('\\/')
    candidates=[inc/version] if version else list(inc.glob('10.*'))
    candidates=[p for p in candidates if (p/'um/windows.h').is_file()]
    if len(candidates)!=1:return ()
    return tuple(candidates[0]/name for name in ('ucrt','um','shared','winrt','cppwinrt'))


@lru_cache(maxsize=8)
def fallback(vc):
    if not vc:
        from msvc_frontend import TOOLS
        tools=os.environ.get('VCToolsInstallDir')
        if tools and local(Path(tools)):vc=Path(tools)/'include'
        else:
            providers=[p for p in TOOLS.glob('*/include') if (p/'vector').is_file()]
            # Preserve the editor's standalone toolset when no build was selected.
            vc=max(providers,key=lambda p:tuple(map(int,p.parent.name.split('.'))),default=None)
    roots=([vc] if vc else [])+list(installed_sdk())
    return tuple(roots)


def implicit_roots(driver,build,watch=None,hints=()):
    vc=vc_root(driver)
    files=Path(build).parent/'CMakeFiles'
    if local(files):
        log=files/'CMakeConfigureLog.yaml'
        if watch is not None:watch[log]=revision(log)
        for p in (log,*files.glob('*/CMakeCXXCompiler.cmake')):
            stamp=revision(p)
            if watch is not None:watch[p]=stamp
            groups=[g for g in configured(p,stamp) if not vc or vc in g]
            if len(groups)==1:return groups[0],str(p)
            if len(groups)>1:
                # Two recorded environments disagree. Don't choose one by date.
                return ((vc,) if vc else ()), 'ambiguous '+str(p)
    if hints and (not vc or vc in hints):return tuple(hints),'CMake toolchains'
    env=tuple(Path(s) for s in os.environ.get('INCLUDE','').split(';') if s and local(Path(s)))
    if env and (not vc or vc in env):return env,'process INCLUDE'
    return fallback(vc),'installed toolchain (inferred)'


def candidates(file,relative,quoted,profile,parents=()):
    if relative.anchor:
        if local(relative):yield relative,False
        return
    seen=set()
    groups=(((file.parent,*parents) if quoted else (),False),
            (profile.includes,False),(profile.system,True))
    for dirs,implicit in groups:
        for folder in dirs:
            if folder in seen or not local(folder):continue
            seen.add(folder)
            p=folder/relative
            if '..' in relative.parts:
                p=Path(os.path.abspath(p))
                if p.parent==p or not local(p):continue
            yield p,implicit or str(folder) in profile.external
