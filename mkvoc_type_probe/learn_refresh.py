"""Replay module creation, replacement and live edits in a single editor session."""
from pathlib import Path
import json
from tempfile import TemporaryDirectory
from shutil import copyfile

from cpp_ast import Parser
from learn_f12 import PROJECT, BUILD, snapshot
from semantic_server import Project


def verify(parser,root,sandbox):
    source = next((root/'samples').glob('lesson47_*/src'))
    main = sandbox/'main.cpp'
    interface = sandbox/'workbench.cppm'
    bmi = sandbox/'bmi'
    copyfile(source/main.name,main)
    session = Project(parser,'',library=bmi)
    text = main.read_text(encoding='utf-8-sig')
    session.change(str(main),text,1)
    events = []

    def check(stage,word,file=None,line=None,overlay=None):
        row,col = next((i,row.index(word)) for i,row in enumerate(text.splitlines()) if word in row)
        results = session.request(dict(op='definition',path=str(main),version=1,line=row,character=col+1))
        found = []
        for hit in results:
            path = Path(hit['path'])
            current = overlay if overlay is not None else path.read_text(encoding='utf-8-sig')
            if 'range' in hit:
                pos = hit['range']['start']
                l,c = pos['line'],pos['character']
            else:
                l = hit['line']
                prefix = current.splitlines()[l].encode()[:hit['byte']].decode()
                c = len(prefix.encode('utf-16-le'))//2
            tail = current.splitlines()[l].encode('utf-16-le')[2*c:].decode('utf-16-le')
            found.append((path.name,l+1,c+1,tail.startswith(word)))
        expected = []
        if file:
            expected = [(file,line,14 if word=='WorkbenchWindow' else 6,True)]
        if found!=expected:
            raise AssertionError((stage,word,found,expected))
        events.append(dict(stage=stage,word=word,targets=found))

    check('no interface','WorkbenchWindow')
    check('no IFC','run')
    for file in source.glob('*.cppm'):
        copyfile(file,sandbox/file.name)
    check('interface created','WorkbenchWindow','workbench.cppm',33)
    raw = interface.read_bytes()
    interface.write_bytes(b'\n\n'+raw)
    check('closed file changed','WorkbenchWindow','workbench.cppm',35)
    overlay = '\n'+raw.decode('utf-8-sig')
    session.change(str(interface),overlay,1)
    check('unsaved interface','WorkbenchWindow','workbench.cppm',34,overlay)
    session.close(str(interface))
    check('back on disk','WorkbenchWindow','workbench.cppm',35)
    other = interface.with_name('other.cppm')
    interface.rename(other)
    check('file renamed','WorkbenchWindow','other.cppm',35)
    other.write_bytes(raw.replace(b'export module workbench;',b'export module replacement;'))
    check('module renamed','WorkbenchWindow')
    other.write_bytes(raw)
    check('module restored','WorkbenchWindow','other.cppm',33)

    bmi.mkdir()
    for file in (root/'bmi').glob('*.ifc'):
        copyfile(file,bmi/file.name)
    check('IFCs generated','run','engine.cppm',82)
    partition = bmi/'mkui-engine.ifc'
    partition.write_bytes(b'')
    check('incomplete IFC','run')
    copyfile(root/'bmi'/partition.name,partition)
    check('IFC republished','run','engine.cppm',82)
    check('source binding preserved','WorkbenchWindow','other.cppm',33)
    return events


if __name__=='__main__':
    root,_,_,_ = snapshot(PROJECT)
    with Parser() as parser, TemporaryDirectory(dir=BUILD/'learn-f12',prefix='refresh-') as tmp:
        events = verify(parser,root,Path(tmp))
    report = BUILD/'learn-f12'/'refresh.json'
    report.write_text(json.dumps(events,indent=2),encoding='utf8')
    print(len(events),'checks passed',report)
