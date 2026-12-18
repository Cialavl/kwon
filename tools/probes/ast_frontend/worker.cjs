// One persistent WASM instance. Source text is received on stdin, never loaded by path.
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { createInterface } = require('node:readline');
const base = path.resolve(__dirname, '../../build/mkvoc_type_probe/ast/node_modules/cxx-frontend');
const cxx = require(base);
const version = require(path.join(base, 'package.json')).version;
if (version !== '1.1.27') throw Error('Unexpected cxx-frontend version ' + version);

function parse(source, file, wrapped = false) {
  const offset = wrapped ? 1 : 0;
  // Non-terminated editor buffers can get end locations on a phantom line
  // after earlier requests. Never include the added newline in the root span.
  const input = (wrapped ? 'module __ast_input;\n' : '') + source
              + (source.endsWith('\n') ? '' : '\n');
  const parser = new cxx.Parser({source: input, path: file});
  try {
    parser.parse();
    const ast = parser.getAST();
    if (!ast) throw Error('No root returned');
    // The pinned front end only handles import declarations in module parsing mode.
    // Reparse a non-module TU with imports and remove the artificial declaration.
    if (!wrapped && ast.is(cxx.ASTKind.TranslationUnit) && /^[ \t]*import\s+/m.test(source)) {
      return parse(source, file, true);
    }
    const diagnostics = parser.getDiagnostics().map(d => ({
      category: /^file '.*' not found/.test(d.message) ? 'include'
              : /^#warning\b/.test(d.message) ? 'warning' : 'syntax',
      message: d.message, span:[d.startLine-offset,d.startColumn,d.endLine-offset,d.endColumn]
    }));
    const nodes = [], stack = [];
    let skip = -1;
    ast.walk().preVisit(({node,depth,slot}) => {
      if (skip >= 0 && depth > skip) return;
      skip = -1;
      const parent = depth ? stack[depth-1] : -1;
      const role = cxx.ASTSlot[slot] || '';
      if (node instanceof cxx.Token) {
        if (parent >= 0 && ['identifierLoc','opLoc','accessLoc','thisLoc','operatorLoc','exportLoc',
                            'templateLoc','typenameLoc','ellipsisLoc','arrowLoc','constevalLoc',
                            'exclaimLoc','staticLoc','mutableLoc','constexprLoc'].includes(role)) {
          const rec = nodes[parent];
          (rec[7] ||= {})[role] = node.getText();
        }
        return;
      }
      const kind = cxx.ASTKind[node.getKind()];
      const start = node.getStartLocation(), end = node.getEndLocation();
      if (wrapped && depth===1 && kind==='ModuleDeclaration' && start?.startLine===1) {
        skip = depth;
        return;
      }
      stack[depth] = nodes.length;
      nodes.push([parent,wrapped && depth===0 ? 'TranslationUnit' : kind,role,
        start ? start.startLine-offset : 0,start?.startColumn || 0,
        end ? end.endLine-offset : 0,end?.endColumn || 0]);
    });
    return {version,wrapped,diagnostics,nodes};
  } finally {
    parser.dispose();
  }
}

function preprocess(source, file) {
  const pp = new cxx.Preprocessor();
  try {
    pp.canResolveFiles = false;
    return pp.preprocess(source, file);
  } finally {
    pp.dispose();
  }
}

// TranslationUnit exposes source locations of arguments independently of
// the printed preprocessed text. The lexer can merge adjacent strings.
function expansion(msg) {
  const plain = preprocess(msg.text, msg.path);
  const marked = preprocess(msg.marked, msg.path);
  const unit = new cxx.TranslationUnit();
  try {
    unit.preprocess(msg.text,msg.path);
    const origins = [];
    for (const t of unit.tokens()) {
      const loc = t.getLocation();
      if (loc && t.getKind()!==cxx.TokenKind.EOF_SYMBOL) {
        origins.push([t.getText(),loc.startLine,loc.startColumn,loc.endLine,loc.endColumn]);
      }
    }
    return {plain,marked,origins};
  } finally {
    unit.dispose();
  }
}

// A virtual header store, limited to directives sent for this buffer.
// Do not delegate paths supplied by the workspace to the OS.
function directives(msg) {
  const files = new Map(msg.store);
  const key = name => name.replaceAll('\\', '/').split('/').pop();
  const pp = new cxx.Preprocessor({
    systemIncludePaths: ['/'],
    fs: {
      existsSync: name => files.has(key(name)),
      readFileSync: name => files.get(key(name)) ?? ''
    }
  });
  try {
    pp.canResolveFiles = true;
    return {trace: pp.preprocess(msg.text, '/root.cpp')};
  } finally {
    pp.dispose();
  }
}

async function main() {
  await cxx.Parser.init({wasm:fs.readFileSync(path.join(base,'dist/wasm/cxx-js.wasm'))});
  const lines = createInterface({input:process.stdin, crlfDelay:Infinity});
  for await (const line of lines) {
    let answer;
    try {
      const msg = JSON.parse(line);
      answer = msg.op==='directives' ? directives(msg)
             : msg.op==='expand' ? expansion(msg) : parse(msg.text,msg.path);
    } catch (error) {
      answer = {error:String(error)};
    }
    if (!process.stdout.write(JSON.stringify(answer)+'\n')) {
      await new Promise(resolve => process.stdout.once('drain',resolve));
    }
  }
}
main().catch(error=>{ console.error(error); process.exitCode=1; });
