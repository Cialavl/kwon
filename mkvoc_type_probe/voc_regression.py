"""Focused F12 checks independent of the auxiliary Clang table."""
import json
from cpp_ast import Parser
from semantic_server import Project
from voc_f12 import OUT,ROOT,target

COMMANDS = ROOT/'app/gui/windows/commands.cpp'
STATE = ROOT/'app/gui/desktop_state.ixx'
PROBES = (
    (13,'MainWindow','main_window.ixx',11),
    (13,'bind_actions','main_window.ixx',36),
    (17,'app','commands.cpp',14),
    (18,'page','desktop_state.ixx',37),
    (18,'Studio','desktop_state.ixx',11),
    (19,'engine','workflows_api.ixx',308),
    (19,'cancel_run','workflows_api.ixx',365),
    (25,'start_run','workflows_api.ixx',364),
    (29,'pick_text_file','platform_api.ixx',31),
)


def verify():
    doc = COMMANDS.read_text(encoding='utf-8-sig')
    state = STATE.read_text(encoding='utf-8-sig')
    results = []
    with Parser() as parser:
        project = Project(parser,'original')
        for ver in (1,2,3):
            editor = doc
            if ver==2:
                project.change(str(STATE),state.replace('int page =','int current_page ='),ver)
                editor = doc.replace('app->page','app->current_page')
            if ver==3:
                project.close(str(STATE))
                project.saved = None
            u = project.change(str(COMMANDS),editor,ver)
            if ver==2:
                assert not project.saved.load(project,u)
            for line,word,expected,at in PROBES:
                if word=='page' and ver==2:
                    word = 'current_page'
                where = dict(path=str(COMMANDS),version=ver,line=line-1,
                             character=editor.splitlines()[line-1].index(word))
                hits = project.request(dict(op='definition',**where))
                if len(hits)!=1:
                    raise AssertionError((ver,word,hits))
                path,row,col,_ = target(hits[0],word)
                if (path.split('/')[-1],row)!=(expected,at):
                    raise AssertionError((ver,word,path,row))
                source = state.replace('int page =','int current_page =') if (
                    ver==2 and expected==STATE.name) else (ROOT/path).read_text(encoding='utf-8-sig')
                physical = source.splitlines()[row-1].encode('utf-16-le')[(col-1)*2:].decode('utf-16-le')
                if not physical.startswith(word):
                    raise AssertionError((ver,word,path,row,col))
                h = project.request(dict(op='hover',**where))
                if not h or not h.get('text'):
                    raise AssertionError((ver,word,'missing hover'))
                results.append(dict(version=ver,word=word,line=line,path=path,at=row,column=col,
                                    hover=h['text'][:160]))
        # The member declaration must navigate back to its out-of-line body.
        interface = COMMANDS.with_name('main_window.ixx')
        text = interface.read_text(encoding='utf-8-sig')
        project.change(str(interface),text,1)
        hits = project.request(dict(op='definition',path=str(interface),version=1,
                                    line=35,character=text.splitlines()[35].index('bind_actions')))
        if len(hits)!=1 or target(hits[0],'bind_actions')[:2]!=('app/gui/windows/commands.cpp',13):
            raise AssertionError(('reverse',hits))
        results.append(dict(reverse=hits))
    (OUT/'commands-regression.json').write_text(json.dumps(results,indent=2,ensure_ascii=False),encoding='utf-8')
    print(len(results),'passed')


if __name__=='__main__':
    verify()
