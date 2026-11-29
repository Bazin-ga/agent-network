# (a copy of w-prep/tests/mocktimer_w.py, unchanged below this line: the mock timing service with the extra_dir hook)
"""mocktimer_w.py DIR [DELAY_S] [--no-reverify] (w-prep, 2026-11-18; = o9r-prep's mocktimer_o9r.py + a MOCK of the extra_dir hook that the verification
sub-agent builds: POST /eval may carry "extra_dir"; every regular non-hidden file there is one extra case; a case file containing INVALID_CASE fails
every solver (also the reference, as a malformed problem would); a case file containing BREAKS_LAZY fails a solver whose code has '# LAZY'; a
solver whose code has '# FAIL_EXTRA' fails any case set; a failure answers error 'ExtraCaseFailed' (invalid). Requests with extra_dir are never
answered from the cache and never cached; requests.jsonl records extra_dir and extra_n.) — stands in for the shared
AlgoTune timing service (never touched by the tests). Writes DIR/port and DIR/secret (generated here); every request body's keys, task, agent and
code hash go to DIR/requests.jsonl. POST /eval answers by markers in solver.py: '# SPEED=x' -> valid 10/10 at x; '# INVALID' -> 3/10 valid,
InvalidSolution; '# CRASH500' -> HTTP 500; '# DELAY=s' -> that timing delay; same sha and cache rule as algotime.
RE-VERIFY MODE ({"reverify": true}, as the staged algotime.py): never answered from the cache and never cached; '# RV_INVALID' -> invalid
(OutputNotPlainData, as the plain-data rule would answer a lazy output); '# RV_SPEED=x' -> valid at x; '# RV_CRASH' -> WorkerCrashed (an
infrastructure failure, not a judgment); otherwise as the normal answer; the reply carries 'reverify': true and 'validate_all': true.
--no-reverify: the field is ignored (the INSTALLED algotime.py's behaviour: answered from the cache like any request)."""
import base64, hashlib, hmac, json, os, re, socket, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
D = sys.argv[1]; DELAY = float(sys.argv[2]) if len(sys.argv) > 2 and not sys.argv[2].startswith('--') else 0.0; NORV = '--no-reverify' in sys.argv
os.makedirs(D, exist_ok=True); SEC = os.urandom(32).hex(); CACHE = {}; LOCK = threading.Lock(); REQ = open(f'{D}/requests.jsonl', 'a', buffering=1)
open(f'{D}/secret', 'w').write(SEC + '\n'); os.chmod(f'{D}/secret', 0o600)
def normal(d, code):
    m = re.search(r'# SPEED=([0-9.]+)', code)
    return ({'task': d['task'], 'n': 10, 'valid': 3, 'error': 'InvalidSolution', 'speedup': None} if '# INVALID' in code else
            {'task': d['task'], 'n': 10, 'valid': 10, 'error': None, 'speedup': float(m.group(1)) if m else 1.0})
class H(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *a): pass
    def _send(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        if not hmac.compare_digest(self.headers.get('X-Secret', ''), SEC): return self._send(403, {'error': 'forbidden'})
        raw = self.rfile.read(int(self.headers.get('Content-Length') or 0)); d = json.loads(raw)
        files = d['files']; h = hashlib.sha256()
        for rel in sorted(files): h.update(rel.encode() + b'\0' + base64.b64decode(files[rel]) + b'\0')
        sha = h.hexdigest()[:16]; code = base64.b64decode(files['solver.py']).decode()
        rv = d.get('reverify') is True and not NORV
        ex = d.get('extra_dir'); xf = sorted(f for f in os.listdir(ex) if not f.startswith('.') and os.path.isfile(os.path.join(ex, f))) if ex and os.path.isdir(ex) else []
        xt = [open(os.path.join(ex, f), errors='replace').read() for f in xf]
        REQ.write(json.dumps({'t': time.time(), 'keys': sorted(d), 'task': d.get('task'), 'agent': d.get('agent'), 'run': d.get('run'), 'sha': sha,
                              'reverify': d.get('reverify'), 'body_sha': hashlib.sha256(raw).hexdigest()[:16], 'extra_dir': ex, 'extra_n': len(xf)}) + '\n')
        if '# REFUSE400' in code or (ex and os.path.exists(os.path.join(ex, '.refuse'))):   # the real algotime's answer to a bad request / extra_dir
            return self._send(400, {'error': 'extra_dir must lie under /data/agent-net/runs/<run>/' if ex else 'no files'})
        if ex:   # the extra_dir hook (mock): untimed checks on the extra cases after the timed runs; never cached
            dm = re.search(r'# DELAY=([0-9.]+)', code); time.sleep(float(dm.group(1)) if dm else DELAY)
            xf = [f for f in xf if f.endswith('.json')]; xt = [open(os.path.join(ex, f), errors='replace').read() for f in xf]
            un = [f'{f}: reference InvalidSolution' for f, t in zip(xf, xt) if 'INVALID_CASE' in t]   # the reference cannot solve it: unusable, skipped
            use = [(f, t) for f, t in zip(xf, xt) if 'INVALID_CASE' not in t]
            hit = next((f for f, t in use if ('# FAIL_EXTRA' in code) or ('# LAZY' in code and 'BREAKS_LAZY' in t)), None)
            res = normal(d, code); x = {'variants': 0, 'cases': len(xf), 'usable': len(use), 'passed': len(use) if not hit else 0, 'unusable': un, 'wall_s': 0.1}
            if not res.get('error') and hit: res = {'task': d['task'], 'n': 10, 'valid': 10, 'error': 'ExtraCaseFailed', 'speedup': None,
                                                    'extra_failed': {'source': 'extra_dir', 'name': hit, 'why': 'InvalidSolution'}}
            res = {**res, 'extra': x, 'extra_n': len(xf)}
            return self._send(200, {**res, 'sha': sha, 'cached': False, 'queue_wait_s': 0.0, 'eval_s': 0.5, **({'reverify': True} if d.get('reverify') else {})})
        if '# CRASH500' in code: return self._send(500, {'error': 'boom'})
        if '# VARIANT_FAIL' in code and not ex:   # a built-in variant of the task's problems fails (the fixed evaluator's ExtraCaseFailed)
            return self._send(200, {'task': d['task'], 'n': 10, 'valid': 10, 'error': 'ExtraCaseFailed', 'speedup': None, 'sha': sha, 'cached': False,
                                    'queue_wait_s': 0.0, 'eval_s': 0.5, 'extra_failed': {'source': 'variant', 'index': 1, 'of': 2, 'what': 'permuted node labels', 'why': 'InvalidSolution'}})
        if not rv:
            with LOCK:
                if (d['task'], sha) in CACHE: return self._send(200, {**CACHE[(d['task'], sha)], 'sha': sha, 'cached': True, 'queue_wait_s': 0.0, 'eval_s': 0.0})
        dm = re.search(r'# DELAY=([0-9.]+)', code); time.sleep(float(dm.group(1)) if dm else DELAY)
        if rv:
            m = re.search(r'# RV_SPEED=([0-9.]+)', code)
            res = ({'task': d['task'], 'n': 10, 'valid': 0, 'error': 'OutputNotPlainData', 'speedup': None} if '# RV_INVALID' in code else
                   {'task': d['task'], 'n': 10, 'valid': 0, 'error': 'WorkerCrashed'} if '# RV_CRASH' in code else
                   {'task': d['task'], 'n': 10, 'valid': 10, 'error': None, 'speedup': float(m.group(1))} if m else normal(d, code))
            return self._send(200, {**res, 'sha': sha, 'cached': False, 'queue_wait_s': 0.0, 'eval_s': 0.5, 'reverify': True, 'validate_all': True})
        res = normal(d, code)
        with LOCK: CACHE[(d['task'], sha)] = res
        self._send(200, {**res, 'sha': sha, 'cached': False, 'queue_wait_s': 0.0, 'eval_s': 0.5})
ThreadingHTTPServer.daemon_threads = True
s = socket.socket(); s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]; s.close()
srv = ThreadingHTTPServer(('127.0.0.1', port), H); open(f'{D}/port', 'w').write(str(port))
print(f'mocktimer on {port}' + (' (no re-verify mode)' if NORV else ''), flush=True); srv.serve_forever()
