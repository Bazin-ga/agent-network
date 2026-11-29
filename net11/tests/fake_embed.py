# (a copy of o9-prep/tests/fakes_o8.py, unchanged below this line: the deterministic bag-of-words embedding)
"""fakes_o8.py — a deterministic embedding service for the net10o8 offline tests (o8-prep, 2026-11-17): every word (\\w+, lower case) is
one hashed axis of a 4096-d vector, so the cosine of two texts is |shared words| / sqrt(|words A| x |words B|) (a bag-of-words overlap;
hash collisions are negligible). Counts requests and texts. Never the shared embedding service."""
import hashlib, json, math, re, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
ThreadingHTTPServer.daemon_threads = True
DIM = 4096
def vec(text):
    v = [0.0] * DIM
    for w in set(re.findall(r'\w+', text.lower())): v[int(hashlib.sha256(w.encode()).hexdigest(), 16) % DIM] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]
def cos(a, b): return sum(x * y for x, y in zip(vec(a), vec(b)))
class FakeEmbedO8:
    def __init__(self):
        self.requests = 0; self.texts = 0; me = self
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                n = int(self.headers.get('Content-Length') or 0); t = json.loads(self.rfile.read(n))['texts']
                me.requests += 1; me.texts += len(t)
                b = json.dumps({'vecs': [vec(x) for x in t]}).encode()
                self.send_response(200); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
        self.srv = ThreadingHTTPServer(('127.0.0.1', 0), H); threading.Thread(target=self.srv.serve_forever, daemon=True).start(); self.port = self.srv.server_address[1]
