"""Check exact physical destinations, activity and target attribution at historical conditional sites."""
from opencv_built import *
from semantic_server import Project
from cpp_ast import Parser
from cpp_source_context import SourceIndex
from collections import defaultdict
import cpp_workspace_cache,csv

def main():
    db=connect()
    digests=dict(db.execute('select path,sha from files'))
    grouped=defaultdict(list)
    with (HOME/'kwon092spell-pending.csv').open(encoding='utf-8-sig') as src:
        for row in csv.DictReader(src):
            if row['status']=='conditional':grouped[row['path']].append(row)
    cpp_workspace_cache.INDEX=HOME/'cache'/f'activity93-{os.getpid()}.sqlite3'
    index=SourceIndex(SRC)
    result=[]
    with Parser() as parser:
        for name,items in grouped.items():
            path=SRC/name
            project=Project(parser,'')
            project.local_modules.select((str(BUILD),'Release',''),str(SRC))
            project.local_modules.sources[SRC]=index
            unit=project.change(str(path),read(path,digests[name]),1)
            # Match VS Code's cold-start order, including a semantic token
            # request before the AST viewer. No expected result enters Kwon.
            req=dict(path=str(path),version=1,line=0,character=0)
            project.request(dict(op='tokens',**req))
            project.request(dict(op='poll',**req))
            summary=project.request(dict(op='editorAst',**req))['summary']
            assert not summary['diagnostics'],(name,summary['frontend'],summary['diagnostics'][:3])
            if unit.header_variants:
                assert summary['kinds'].get('BuildTarget')==len(unit.header_variants)
            for item in items:
                req=dict(path=str(path),version=1,line=int(item['line'])-1,character=int(item['col'])-1)
                hits=project.request(dict(op='definition',**req))
                state=project.request(dict(op='buildActivity',**req))
                targets=[[relative(h['path']),h['range']['start']['line']+1,h['range']['start']['character']+1] for h in hits]
                ok=len(hits)==1 and targets[0] in json.loads(item['reference']) and not hits[0].get('kwonCondition')
                if state.get('targets'):ok=ok and hits[0].get('kwonTargets')==state['targets']
                if not ok:print('Review',name,item['line'],hits,flush=True)
                result.append(dict(path=name,word=item['word'],line=item['line'],entry=state.get('source'),
                     visits=state.get('visits'),targets=state.get('targets'),actual=targets,ok=ok))
            assert not unit.tree.diagnostics,(name,unit.tree.diagnostics[:3])
            print(name,summary['frontend'],len(items),sum(bool(r['ok']) for r in result),flush=True)
    (HOME/'conditions093.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    assert len(result)==33 and all(r['ok'] for r in result)
if __name__=='__main__':main()
