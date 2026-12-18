"""Replay Kwon JSON lines over real, independent child process pipes (Windows)."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
from contextlib import ExitStack
from datetime import datetime

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / 'mkvoc_type_probe'
NATIVE = ROOT / 'build/native/kwon-x64/kwon-server.exe'
sys.path[:0] = [str(ROOT / 'tests/protocol'), str(BACKEND)]
import cases
import run_version


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')) + '\n'


def normalized(value):
    if isinstance(value, list):
        items = [normalized(v) for v in value]
        return sorted(items, key=lambda x: json.dumps(x, sort_keys=True))
    if isinstance(value, dict):
        return {k: os.path.normcase(os.path.normpath(v)) if k == 'path' else normalized(v)
                for k, v in value.items()}
    return value


class Counters(ctypes.Structure):
    _fields_ = [('size', ctypes.c_uint32), ('faults', ctypes.c_uint32),
                ('peak', ctypes.c_size_t), ('rest', ctypes.c_size_t * 7)]


def peak_bytes(process):
    # PeakWorkingSetSize of the server itself. Child Node workers are separate.
    data = Counters()
    data.size = ctypes.sizeof(data)
    handle = ctypes.c_void_p(int(process._handle))
    if not ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(data), data.size):
        raise ctypes.WinError()
    return data.peak


class Server:
    def __init__(self, engine, folder):
        self.engine = engine
        self.folder = folder
        self.responses = queue.Queue()
        self.stderr = (folder / f'{engine}.stderr').open('ab')
        self.rows = (folder / f'{engine}.jsonl').open('a', encoding='utf-8')
        self.offset = self.stderr.tell()
        command = ([str(NATIVE)] if engine == 'native' else
                   [sys.executable, '-E', '-s', '-B', '-X', 'utf8', 'semantic_server.py', ''])
        self.child = subprocess.Popen(command, cwd=BACKEND, creationflags=subprocess.CREATE_NO_WINDOW,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.stderr)
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        for line in self.child.stdout:
            self.responses.put((time.perf_counter(), line))
        self.responses.put((time.perf_counter(), b''))

    def record(self, **fields):
        end = self.stderr.tell()
        self.rows.write(encode(dict(pid=self.child.pid, stderr_bytes=[self.offset, end], **fields)))
        self.rows.flush()
        self.offset = end

    def send(self, data):
        self.start = time.perf_counter()
        self.child.stdin.write(data)
        self.child.stdin.flush()

    def receive(self, batch):
        pending = {req['id']: (name, req, expected) for name, req, expected in batch}
        answers = {}
        while pending:
            try:
                finished, raw = self.responses.get(timeout=60)
            except queue.Empty:
                raise TimeoutError(f'{self.engine}: no reply to {list(pending)}') from None
            if not raw:
                raise RuntimeError(f'{self.engine} exited ({self.child.poll()}) with pending {list(pending)}')
            message = json.loads(raw)
            ident = message.pop('id')
            name, request, expected = pending.pop(ident)
            actual = normalized(message)
            matched = actual == normalized(expected) if expected is not None else None
            self.record(name=name, request=request, version=request.get('version'),
                        raw=raw.decode(), normalized=actual, expected=expected, matched=matched,
                        elapsed_ms=round((finished - self.start) * 1000, 3), peak_bytes=peak_bytes(self.child))
            answers[ident] = (actual, matched)
        return answers

    def close(self, crash=False):
        if self.rows.closed:
            return
        timed_out = False
        try:
            if crash:
                self.child.kill()
            self.child.stdin.close()
            try:
                self.child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                timed_out = True
                self.child.kill()
                self.child.wait()
            self.reader.join(timeout=2)
            self.child.stdout.close()
            extra = []
            while not self.responses.empty():
                _, line = self.responses.get_nowait()
                if line:
                    extra.append(line.decode(errors='replace'))
            self.record(event='forced exit' if crash else 'exit', returncode=self.child.returncode,
                        timed_out=timed_out, unexpected=extra)
            if timed_out or extra or (not crash and self.child.returncode != 0):
                raise RuntimeError(f'unexpected {self.engine} exit, see {self.folder}')
        finally:
            self.rows.close()
            self.stderr.close()


def replay(folder, engines, batches):
    mismatches = {engine: [] for engine in engines}
    differences = []
    count = 0
    with ExitStack() as stack:
        def start(engine):
            server = Server(engine, folder)
            stack.callback(server.close)
            return server

        servers = {engine: start(engine) for engine in engines}
        for batch in batches:
            if batch is None:
                servers['native'].close(crash=True)
                servers['native'] = start('native')
                continue
            data = b''.join(encode(req).encode() for _, req, _ in batch)
            for server in servers.values():
                server.send(data)
            results = {engine: server.receive(batch) for engine, server in servers.items()}
            for name, req, _ in batch:
                count += 1
                answers = []
                for engine, result in results.items():
                    actual, matched = result[req['id']]
                    answers.append(actual)
                    if matched is False:
                        mismatches[engine].append(name)
                        print(engine, name, actual)
                if len(answers) == 2 and answers[0] != answers[1]:
                    differences.append(name)
    return dict(requests=count, mismatches=mismatches, differences=differences)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('suite', choices=('navigation', 'lifecycle'))
    parser.add_argument('--trace', type=Path, help='Replay a local extension request JSONL instead of navigation cases')
    args = parser.parse_args()
    if args.trace and args.suite != 'navigation':
        parser.error('--trace requires navigation')
    engines = ['native'] if args.suite == 'lifecycle' else ['native', 'python']
    if args.trace:
        batches = [[(str(i), json.loads(line), None)] for i, line in
                   enumerate(args.trace.read_text(encoding='utf-8').splitlines(), 1) if line.strip()]
    else:
        batches = list(getattr(cases, args.suite)())
    folder = ROOT / 'build/native/replay' / (datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '-' + args.suite)
    folder.mkdir(parents=True)
    print(folder, flush=True)
    inputs = dict(protocol=1, suite=args.suite, batches=run_version.digest(batches))
    versions = {}
    for engine in engines:
        backend = ({f.name: run_version.file_id(f) for f in (NATIVE, NATIVE.with_name('zstd.dll'))}
                   if engine == 'native' else None)
        versions[engine] = run_version.measurement('protocol', inputs, engine='kwon-' + engine,
                                                   backend=backend)
    (folder / 'versions.json').write_text(encode(versions), encoding='utf-8')
    (folder / 'inputs.json').write_text(encode(batches), encoding='utf-8')
    try:
        summary = replay(folder, engines, batches)
    except Exception as error:
        (folder / 'failure.txt').write_text(str(error), encoding='utf-8')
        raise
    (folder / 'summary.json').write_text(encode(summary), encoding='utf-8')
    print(summary)
    return int(bool(summary['mismatches']['native']))


if __name__ == '__main__':
    sys.exit(main())
