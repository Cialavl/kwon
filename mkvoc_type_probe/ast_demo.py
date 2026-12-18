"""Interactive-sized examples against the isolated mkvoc sources and IFC snapshots."""
import argparse
import json
from pathlib import Path
import sys

from ast_ifc import AstEngine, Editor, module_session
from cpp_ast import Parser, ParseError
from cross_probe import PROVIDER, RECEIVERS
from editor_probe import MOD, BUILDERS
from ifc_cpp import Unsupported, Invalid

BASE = Path(__file__).resolve().parents[1]/'build/mkvoc_type_probe'


def source(engine,module,folder):
    data = (BASE/folder/engine.units[module].source).read_bytes()
    if not engine.source_matches(module,data):
        raise ValueError('source and IFC snapshots disagree for '+module)
    return data.decode('utf-8-sig')


def editor(engine):
    return Editor(engine,source(engine,MOD,'src'),MOD,BUILDERS,'Mk::ui',
                  'statusUI','layout','View','window')


def cross_session(engine):
    text = source(engine,PROVIDER,'cross_src')
    callers = {m:(source(engine,m,'cross_src'),'layout','root') for m in RECEIVERS}
    return module_session(engine,BUILDERS,'Mk::ui',PROVIDER,text,'formWithResults',
                          ['formCard'],callers),text


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--stdin',action='store_true',help='read an edited main_layout.ixx as UTF-8')
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument('--definition',nargs=2,type=int,metavar=('LINE','COLUMN'))
    mode.add_argument('--query',help='subscript expression on window')
    options = ap.parse_args()
    with Parser() as parser:
        ed = editor(AstEngine(BASE/'ifc',parser))
        text = sys.stdin.buffer.read().decode('utf-8-sig') if options.stdin else ed.source
        try:
            ed.project(text)
            if options.definition:
                out = ed.definition(*options.definition)
            else:
                out = dict(expression=options.query,type=ed.query(options.query))
        except (Unsupported,Invalid,ParseError) as exc:
            print(json.dumps(dict(error=str(exc)),ensure_ascii=False))
            return 1
    print(json.dumps(out,ensure_ascii=False,indent=2))
    return 0


if __name__=='__main__':
    sys.exit(main())
