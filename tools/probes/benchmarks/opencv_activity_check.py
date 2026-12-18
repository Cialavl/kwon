"""Exercise the regular semantic server, with no answer database connected to it."""
from opencv_built import *
from cpp_ast import Parser
from semantic_server import Project
import cpp_workspace_cache
from tempfile import TemporaryDirectory

def request(server,p,op,line,col=0):
    return server.request(dict(op=op,path=str(p),version=server.versions[str(p).casefold()],
                               line=line-1,character=col))

def open_file(server,p):
    server.change(str(p),p.read_text(encoding='utf8'),1)

def fixture(parser):
    with TemporaryDirectory(dir=HOME) as folder:
        root=Path(folder)
        header=root/'choice.hpp'
        source=root/'unit.cpp'
        helper=root/'config.h'
        helper.write_text('#define READY 1\n')
        header.write_text('#pragma once\n#if READY && defined(LOCAL) && FLAG == 7\n'
                          '#define WHICH 17\ninline int enabled=WHICH;\n#else\n'
                          '#define WHICH 32\ninline int disabled=WHICH;\n#endif\ninline int value=WHICH;\n')
        source.write_text('#define LOCAL 1\n#include "choice.hpp"\n')
        db=root/'compile_commands.json'
        def config(number):
            db.write_text(json.dumps([dict(directory=folder,file=str(source),
                arguments=['cl.exe','/std:c++17','/MD','/DFLAG='+str(number),'/FIconfig.h','/I'+folder,str(source)])]))
        config(7)
        project=Project(parser,'')
        project.local_modules.select((folder,'',''),folder)
        open_file(project,source)
        hit=request(project,source,'definition',2,12)
        assert hit and Path(hit[0]['path'])==header,hit
        open_file(project,header)
        def check(active,excluded):
            hit=request(project,header,'definition',9,18)
            record=request(project,header,'buildActivity',excluded)
            print(active,record,hit,flush=True)
            assert record['status']=='inactive' and record['source']==str(source)
            assert request(project,header,'buildActivity',active)['status']=='active'
            assert len(hit)==1 and Path(hit[0]['path'])==header and hit[0]['range']['start']['line']==active-1
            assert request(project,header,'definition',excluded+1,22)==[]
            tokens=request(project,header,'tokens',1)
            assert any(t[0]==excluded and t[4]&32 for t in tokens),tokens
            assert not any(t[0]==active and t[4]&32 for t in tokens),tokens
        check(3,6)
        project.change(str(source),'#define LOCAL 1\n#undef LOCAL\n#include "choice.hpp"\n',2)
        check(6,3)
        project.change(str(source),source.read_text(),3)
        check(3,6)
        config(100)
        check(6,3)
        project.close(str(source))
        check(6,3)
        config(7)
        check(3,6)

def opencv(parser):
    header=SRC/'modules/core/include/opencv2/core/mat.hpp'
    definition=SRC/'modules/core/include/opencv2/core/cvdef.h'
    for path,expected in [('modules/stitching/llvm/blenders.cpp',413),('modules/ptcloud/test/test_pose_graph.cpp',420)]:
        parent=SRC/path
        project=Project(parser,'')
        project.local_modules.select((str(BUILD),'Release',''),str(SRC))
        open_file(project,parent)
        status=request(project,parent,'buildActivity',1)
        if expected==413:
            assert request(project,parent,'buildActivity',51)['status']=='inactive'
        open_file(project,header)
        hit=request(project,header,'definition',97,3)
        record=request(project,header,'buildActivity',97)
        print(path,expected,status['status'],record['status'],record['source'],hit,flush=True)
        assert record['source']==str(parent) and record['status']=='active'
        assert len(hit)==1 and Path(hit[0]['path'])==definition and hit[0]['range']['start']['line']==expected-1
        open_file(project,definition)
        active=request(project,definition,'buildActivity',expected)
        inactive=request(project,definition,'buildActivity',833-expected)
        assert active['status']=='active' and inactive['status']=='inactive',(active,inactive)

def switch(parser):
    import csv
    path=SRC/'apps/version/opencv_version.cpp'
    with (HOME/'activity-review.csv').open(encoding='utf-8-sig',newline='') as stream:
        items=[r for r in csv.DictReader(stream) if SRC/r['path']==path and r['build_state']=='varies']
    assert len(items)==11
    project=Project(parser,'')
    project.local_modules.select((str(BUILD),'Release',''),str(SRC))
    open_file(project,path)
    for target,state in [('', 'varies'),('opencv_version','active'),('opencv_version_win32','inactive'),
                         ('opencv_version','active'),('','varies')]:
        project.local_modules.select((str(BUILD),'Release',target),str(SRC))
        for item in items:
            line,col=int(item['line']),int(item['col'])-1
            hits=request(project,path,'definition',line,col)
            info=request(project,path,'buildActivity',line,col)
            assert info['status']==state,(target,info,hits)
            if state=='inactive':assert not hits,hits
            else:
                assert len(hits)==1 and not hits[0].get('kwonCondition'),hits
                if state=='varies':assert hits[0]['kwonTargets']==['opencv_version'],hits
                pos=hits[0]['range']['start']
                assert [relative(hits[0]['path']),pos['line']+1,pos['character']+1] in json.loads(item['reference'])
        print('Target',target or 'all',state,len(items),flush=True)

if __name__=='__main__':
    cpp_workspace_cache.INDEX=HOME/'cache'/'activity-test.sqlite3'
    with Parser() as parser:
        fixture(parser)
        opencv(parser)
        switch(parser)
    print('build activity OK')
