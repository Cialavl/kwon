"""Minimal local LSP client for offline SDK indexing. No background or user indexes."""
import json
import os
from pathlib import Path
import subprocess

from cpp_clang_api import LLVM,CACHE

EXE = CACHE.parent/'stdlib-f12/clang-tools/clangd.exe'


class Client:
    def __init__(self,folder):
        self.log = (folder/'log.txt').open('wb')
        env = dict(os.environ,PATH=str(LLVM/'bin')+';'+os.environ['PATH'])
        self.proc = subprocess.Popen([EXE,'--enable-config=false','--background-index=false',
            '--clang-tidy=false','--log=error','-j=2','--pch-storage=memory',
            '--compile-commands-dir='+str(folder)],cwd=folder,env=env,stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,stderr=self.log)
        self.id = 0
        self.responses = {}
        self.diagnostics = {}
        self.request('initialize',dict(processId=os.getpid(),rootUri=folder.as_uri(),
            capabilities={'textDocument':{'definition':{'linkSupport':False}}}))
        self.send('initialized',{})

    def send(self,method,params,query=False):
        req = dict(jsonrpc='2.0',method=method,params=params)
        if query:
            self.id += 1
            req['id'] = self.id
        data = json.dumps(req,ensure_ascii=False).encode('utf8')
        self.proc.stdin.write(f'Content-Length: {len(data)}\r\n\r\n'.encode()+data)
        self.proc.stdin.flush()
        return self.id

    def receive(self):
        length = 0
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError('clangd terminated '+str(self.proc.poll()))
            if not line.strip():
                break
            if line.startswith(b'Content-Length:'):
                length = int(line.split(b':')[1])
        msg = json.loads(self.proc.stdout.read(length))
        if 'id' in msg:
            if 'error' in msg:
                raise ValueError(msg['error'])
            self.responses[msg['id']] = msg['result']
        elif msg.get('method')=='textDocument/publishDiagnostics':
            self.diagnostics[msg['params']['uri']] = msg['params']['diagnostics']

    def result(self,n):
        while n not in self.responses:
            self.receive()
        return self.responses.pop(n)

    def request(self,method,params):
        return self.result(self.send(method,params,True))

    def open(self,path):
        uri = path.as_uri()
        self.send('textDocument/didOpen',dict(textDocument=dict(uri=uri,languageId='cpp',
            version=1,text=path.read_text(encoding='utf-8-sig',errors='replace'))))
        while uri not in self.diagnostics:
            self.receive()
        return [x for x in self.diagnostics[uri] if x['severity']==1]

    def close(self):
        if self.proc.poll() is None:
            self.proc.stdin.close()
            self.proc.wait(timeout=10)
        self.log.close()
