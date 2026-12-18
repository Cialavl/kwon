'use strict';
// Interactive keybinding check. Leave the real editor, providers and input
// handling intact. The test driver sends no navigation or editing commands.
const vscode=require('vscode');
const fs=require('node:fs');
const path=require('node:path');
const out=path.resolve(__dirname,'../../build/mkvoc_type_probe/voc-editor/kwon-live');
exports.run=async function() {
    const ext=vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
    await ext.activate();
    const status={version:ext.packageJSON.version,trusted:vscode.workspace.isTrusted,
        active:ext.isActive,events:[]};
    function record() {
        const group=vscode.window.tabGroups.activeTabGroup;
        const event=group.tabs.map(tab=>[tab.label,tab.isActive,tab.isPreview,tab.isDirty]);
        if (JSON.stringify(status.events.at(-1))!==JSON.stringify(event)) status.events.push(event);
        fs.writeFileSync(path.join(out,'live-window.json'),JSON.stringify(status,null,2));
    }
    record();
    const listener=vscode.window.tabGroups.onDidChangeTabs(record);
    try {
        await new Promise(resolve=>setTimeout(resolve,600000));
    } finally {
        listener.dispose();
    }
};
