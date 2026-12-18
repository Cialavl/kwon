'use strict';
const vscode = require('vscode');
const {tokenTypes,tokenModifiers} = require('./clangd');

const range = r => new vscode.Range(r.start.line,r.start.character,r.end.line,r.end.character);
const location = hit => new vscode.Location(vscode.Uri.file(hit.path),range(hit.range));
const kinds = ('Text Method Function Constructor Field Variable Class Interface Module Property '+
    'Unit Value Enum Keyword Snippet Color File Reference Folder EnumMember Constant Struct Event Operator TypeParameter').split(' ');

function symbol(row) {
    // LSP SymbolKind starts at 1, VS Code SymbolKind at 0.
    const entry = new vscode.DocumentSymbol(row.name,row.detail || '',row.kind-1,
        range(row.range),range(row.selectionRange));
    entry.children = (row.children || []).map(symbol);
    return entry;
}

function markup(contents) {
    const md = new vscode.MarkdownString();
    md.isTrusted = false;
    if (contents.kind==='markdown') md.appendMarkdown(contents.value);
    else md.appendText(contents.value ?? contents);
    return md;
}

function completion(row) {
    const kind = vscode.CompletionItemKind[kinds[row.kind-1]] ?? vscode.CompletionItemKind.Text;
    const item = new vscode.CompletionItem(row.label,kind);
    item.detail = row.detail;
    item.filterText = row.filterText;
    item.sortText = row.sortText;
    if (row.documentation) item.documentation = markup(row.documentation);
    const edit = row.textEdit;
    const text = edit?.newText ?? row.insertText ?? row.label;
    item.insertText = row.insertTextFormat===2 ? new vscode.SnippetString(text) : text;
    if (edit) item.range = edit.range ? range(edit.range) :
        {inserting:range(edit.insert),replacing:range(edit.replace)};
    if (row.additionalTextEdits)
        item.additionalTextEdits = row.additionalTextEdits.map(e=>vscode.TextEdit.replace(range(e.range),e.newText));
    return item;
}

function register(context,selector,query,viewport,tabs) {
    const refresh = new vscode.EventEmitter();
    const legend = new vscode.SemanticTokensLegend(tokenTypes,tokenModifiers);
    let timer;
    function refreshDependents(doc) {
        if (!vscode.languages.match(selector,doc)) return;
        if (vscode.window.visibleTextEditors.some(e=>e.document!==doc && vscode.languages.match(selector,e.document))) {
            clearTimeout(timer);
            timer = setTimeout(()=>refresh.fire(),250);
        }
    }
    async function jump(op,doc,pos,token) {
        const hits = await query(op,doc,pos,token);
        return tabs.expect(doc,viewport.navigation(hits?.map(location)));
    }
    context.subscriptions.push(refresh,{dispose:()=>clearTimeout(timer)},
        vscode.workspace.onDidChangeTextDocument(e=>{if (e.contentChanges.length) refreshDependents(e.document);}),
        vscode.workspace.onDidCloseTextDocument(refreshDependents),
        vscode.languages.registerDocumentSymbolProvider(selector,{
            async provideDocumentSymbols(doc,token) {
                const rows = await query('outline',doc,null,token);
                if (rows && !token.isCancellationRequested) return viewport.remember(doc,rows.map(symbol));
            }
        },{label:'Kwon C++'}),
        vscode.languages.registerDocumentSemanticTokensProvider(selector,{
            onDidChangeSemanticTokens:refresh.event,
            async provideDocumentSemanticTokens(doc,token) {
                const data = await query('tokens',doc,null,token);
                if (data) return new vscode.SemanticTokens(data);
            }
        },legend),
        vscode.languages.registerReferenceProvider(selector,{
            async provideReferences(doc,pos,context,token) {
                const hits = await query(context.includeDeclaration?'references':'usages',doc,pos,token);
                return hits?.map(location);
            }
        }),
        vscode.languages.registerDefinitionProvider(selector,{
            provideDefinition:(doc,pos,token)=>jump('definition',doc,pos,token)
        }),
        vscode.languages.registerDeclarationProvider(selector,{
            provideDeclaration:(doc,pos,token)=>jump('declaration',doc,pos,token)
        }),
        vscode.languages.registerImplementationProvider(selector,{
            provideImplementation:(doc,pos,token)=>jump('implementation',doc,pos,token)
        }),
        vscode.languages.registerTypeDefinitionProvider(selector,{
            provideTypeDefinition:(doc,pos,token)=>jump('type',doc,pos,token)
        }),
        vscode.languages.registerHoverProvider(selector,{
            async provideHover(doc,pos,token) {
                const data = await query('hover',doc,pos,token);
                if (data?.contents) return new vscode.Hover(markup(data.contents),data.range && range(data.range));
            }
        }),
        vscode.languages.registerCompletionItemProvider(selector,{
            async provideCompletionItems(doc,pos,token) {
                const list = await query('complete',doc,pos,token);
                if (list) return new vscode.CompletionList((list.items || list).map(completion),!!list.isIncomplete);
            }
        },'.',':','>'));
}
module.exports = {register};
