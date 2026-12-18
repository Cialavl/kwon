"""Positive and negative controls for the mkvoc syntax and navigation audit."""
import json
from pathlib import Path
from cpp_ast import Parser,Tree
from cpp_environment import extract,uncomment
from cpp_symbols import Unit
from voc_f12 import ROOT,OUT


def checks():
    results = []
    def check(name,value):
        if not value:
            raise AssertionError(name)
        results.append(name)
    profile = extract(['-std:c++23','-DNOMINMAX'],Path.cwd(),Path('build.ninja'))
    check('CMake MSVC dialect',profile.msvc_stl and profile.language=='202302L')
    source = '/* disabled\n#define HIDDEN 123\n*/\n#define VISIBLE 0\n'
    check('disabled define','HIDDEN' not in uncomment(source) and 'VISIBLE' in uncomment(source))
    with Parser() as parser:
        def parse(code,file='controls.cpp'):
            return parser.parse(code,file,profile)
        tree = parse('#include <cinttypes>\nconst char* fmt = "%" PRId64;')
        check('CRT macros',not tree.diagnostics and any(p.name=='cinttypes' for p in tree.external_headers))
        check('absent SDK header',any(d['category']=='include' for d in
              parse('#include <kwon_missing_header_450.h>').diagnostics))
        check('malformed declaration',parse('int value = ;').diagnostics)
        check('pointer calling convention',not parse('using F = int(__stdcall*)(int);').diagnostics)
        check('unknown annotation',parse('using F = int(KWON_UNDECLARED_ABI*)(int);').diagnostics)
        check('ordinary .inc declaration',len(Unit(parse('int real_name;', 'real.inc'),'real.inc').declarations)==1)
        fragment = '// 😀\n{1, 2},\n{3, 4},'
        tree = parse(fragment,'values.inc')
        restored = Tree(tree.path,fragment,tree.snapshot())
        check('fragment list',not tree.diagnostics and [n.text for n in restored.root.walk('IntLiteralExpression')]==['1','2','3','4'])
        check('no synthetic symbols',not Unit(restored,'values.inc').declarations)
        broken = parse('{1,2},\n{3, @},','bad.inc')
        check('fragment error offset',broken.diagnostics and broken.diagnostics[0]['span'][:2]==[2,5])
        check('unclosed fragment',parse('{1, 2},\n{3, 4,','bad.inc').diagnostics)
        sample = ROOT/'backend/audio/playback/playback.cpp'
        text = sample.read_text(encoding='utf-8-sig')
        live = parser.parse('// unsaved\n'+text,sample)
        check('shifted vendor specifier',not live.diagnostics and
              any(n.text=='WINAPI' and n.expanded=='__stdcall' for n in live.root.walk('CallingConventionSpecifier')))
        check('real syntax error survives projection',parser.parse(text+'\nint broken = ;',sample).diagnostics)
        changed = text.replace('using CreateFn', '\n#undef WINAPI\nusing CreateFn')
        check('explicit undef invalidates ABI source',parser.parse(changed,sample).diagnostics)
    dest = OUT.parent/'voc-ast/controls.json'
    dest.write_text(json.dumps(results,indent=2),encoding='utf-8')
    print(len(results),'checks passed')


if __name__=='__main__':
    checks()
