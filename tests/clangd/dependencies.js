'use strict';
// Focused CMake discovery checks. No installed SDK, compiler, or editor required.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {createHash}=require('node:crypto');
const {adapter,base}=require('./dev');
const {loadProject}=require(path.join(adapter,'project'));
const {key}=require(path.join(adapter,'clangd'));
const root=fs.mkdtempSync(path.join(base,'package with spaces-'));
const app=path.join(root,'app'), build=path.join(app,'build');
const lib=path.join(root,'库'), prefix=path.join(root,'SDK');
const api='export module paint;\nexport void draw();\n';
function write(dir,file,contents) {
    const out=path.join(dir,file);
    fs.mkdirSync(path.dirname(out),{recursive:true});
    fs.writeFileSync(out,contents);
    return out;
}
function header(source) {
    const name=Buffer.from(source+'\0');
    const buf=Buffer.alloc(80+name.length);
    buf.write('TQE\x1a',0,'latin1');
    buf.writeUInt16LE(0x2c00,36);
    buf.writeUInt32LE(80,44);
    buf.writeUInt32LE(name.length,48);
    name.copy(buf,80);
    createHash('sha256').update(buf.subarray(36)).digest().copy(buf,4);
    return buf;
}
function row(directory,target,file,extra=[]) {
    return {directory,file,output:'CMakeFiles/'+target+'.dir/'+path.basename(file)+'.obj',
        arguments:['cl.exe','/c',...extra,file]};
}
const sdk=write(prefix,'share/api/paint.cppm',api);
const src=write(lib,'modules/paint.cppm','\uFEFF'+api.replaceAll('\n','\r\n'));
const impl=write(lib,'llvm/draw.cpp','module paint;\nvoid draw() {}\n');
const ifc=write(prefix,'bmi/paint.ifc',header(src));
const config=path.join(prefix,'lib/cmake/paint');
write(config,'paintTargets.cmake','include("'+'$'+'{CMAKE_CURRENT_LIST_DIR}/exports/cxx-modules-Paint.cmake")');
const exported='$'+'{_IMPORT_PREFIX}/';
write(config,'exports/target-colours-release.cmake',
    'set_property(TARGET "UI::colours" PROPERTY IMPORTED_CXX_MODULES_RELEASE\n'+
    '  "paint='+exported+'share/api/paint.cppm,'+exported+'bmi/paint.ifc")');
write(app,'main.cpp','import paint;\n');
write(build,'CMakeCache.txt','Paint_DIR:PATH='+config+'\nCMAKE_BUILD_TYPE:STRING=Release\n');
const imported=row(build,'UI__colours@synth_0',sdk);
write(build,'main.modmap','-reference "paint='+imported.output+'"\n');
write(build,'compile_commands.json',JSON.stringify([
    row(build,'app',path.join(app,'main.cpp'),['@main.modmap']),imported,
    row(build,'unrelated',path.join(app,'extra.cpp'))]));
write(lib,'CMakeLists.txt','project(Palette)\n');
write(lib,'CMakePresets.json',JSON.stringify({configurePresets:[{name:'fast',
    binaryDir:'$'+'{sourceDir}/custom/$'+'{presetName}'}]}));
function producer(location,type='Release',flag='/DRED') {
    const dir=path.join(lib,location);
    write(dir,'CMakeCache.txt','CMAKE_HOME_DIRECTORY:INTERNAL='+lib+'\nCMAKE_BUILD_TYPE:STRING='+type+'\n');
    const definition=row(dir,'core',impl,[flag,'@body.rsp']);
    write(dir,'body.rsp','/DONE');
    write(dir,'compile_commands.json',JSON.stringify([row(dir,'core',src),definition,definition,
        {...row(dir,'core@synth_0',src),output:'CMakeFiles/core@synth_0.dir/module.bmi'},
        {...row(dir,'core@synth_1',src),output:'CMakeFiles/core@synth_1.dir/module.bmi'},
        row(dir,'demo',path.join(lib,'sample.cpp'))]));
    return dir;
}
async function main() {
    const load=()=>loadProject(app,{target:'app'});
    producer('build/debug','Debug');
    const dir=producer('custom/fast');
    const initial=await load();
    assert.deepEqual(initial.commands.map(c=>path.basename(c.file)),['main.cpp','paint.cppm','draw.cpp']);
    assert.equal(initial.dependencies[0].target,'core');
    assert.equal(initial.commands[2].directory,dir);
    assert.equal(initial.dependencies[0].added,1);
    const {targets,imports}=initial.targets;
    const library=targets.findIndex(g=>g.id==='UI::colours');
    assert.ok(library>=0);
    assert.equal(targets.filter(g=>g.files.includes(impl)).length,1);
    assert.ok(targets[library].files.includes(sdk) && targets[library].files.includes(src));
    assert.ok(targets.find(g=>g.files.includes(path.join(app,'main.cpp'))).dependencies.includes(library));
    assert.deepEqual(imports,[[path.join(app,'main.cpp'),'paint',sdk]]);
    assert.equal((await load()).fingerprint,initial.fingerprint);
    write(dir,'body.rsp','/DTWO');
    assert.notEqual((await load()).fingerprint,initial.fingerprint);
    producer('custom/fast','Release','/DBLUE');
    const updated=await load();
    assert.notEqual(updated.fingerprint,initial.fingerprint);
    producer('build/second');
    const ambiguous=await load();
    assert.equal(ambiguous.dependencies.length,0);
    assert.equal(ambiguous.commands.length,2);
    assert.equal(ambiguous.warnings.length,1);
    write(dir,'install_manifest.txt',sdk+'\n');
    assert.equal((await load()).fingerprint,updated.fingerprint);
    fs.writeFileSync(src,api+'// newer\n');
    const changed=await load();
    assert.equal(changed.dependencies.length,0);
    assert.ok(changed.interfaces.has(key(src)));
    fs.writeFileSync(src,api);
    assert.equal((await load()).fingerprint,updated.fingerprint);
    fs.writeFileSync(ifc,Buffer.alloc(32));
    assert.equal((await load()).dependencies.length,0);
    fs.writeFileSync(ifc,header(src));
    write(dir,'compile_commands.json','[');
    assert.equal((await load()).dependencies.length,0);
    producer('custom/fast','Release','/DBLUE');
    assert.equal((await load()).fingerprint,updated.fingerprint);
    console.log('PASS CMake discovery, target selection, fingerprints, ambiguity and version checks');
}
main().catch(e=>{console.error(e);process.exitCode=1;});
