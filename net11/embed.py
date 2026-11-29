"""Semantic vectors from the run's embedding service. Only modules that need them call embed(); with no module that needs them
(config 'semantic' and 'islands' off, or --embed none) nothing is sent and every vector is None (similarity 0)."""
import json, threading, time, urllib.request
import numpy as np
from . import core

URL = None
_cache = {}
OVH = {'embed_req': 0, 'embed_texts': 0, 'embed_asked': 0, 'embed_chars': 0, 'embed_s': 0.0, 'embed_err': 0,
       'cluster_n': 0, 'cluster_s': 0.0, 'cluster_cpu_s': 0.0}
OLK = threading.Lock()


def init(url):
    global URL
    URL = url if url and url != 'none' and (core.on('semantic') or core.on('islands')) else None
    _cache.clear()


def embed(texts):
    if URL is None: return [None] * len(texts)
    todo = [t for t in dict.fromkeys(texts) if t not in _cache]
    with OLK: OVH['embed_asked'] += len(texts)
    if todo:
        t0, ok = time.perf_counter(), False
        try:
            req = urllib.request.Request(URL + '/embed', data=json.dumps({'texts': todo}).encode(), headers={'content-type': 'application/json'})
            for t, v in zip(todo, json.load(urllib.request.urlopen(req, timeout=120))['vecs']): _cache[t] = np.asarray(v, dtype=np.float32)
            ok = True
        finally:
            dt = time.perf_counter() - t0; ch = sum(len(t) for t in todo)
            with OLK: OVH['embed_req'] += 1; OVH['embed_texts'] += len(todo); OVH['embed_chars'] += ch; OVH['embed_s'] += dt; OVH['embed_err'] += 0 if ok else 1
            with core.LOCK: core.log('embed', n=len(todo), asked=len(texts), chars=ch, s=round(dt, 4), ok=ok)
    return [_cache[t] for t in texts]
def one(text): return embed([text])[0]
def unit(v):
    n = float(np.linalg.norm(v)); return v / n if n > 1e-9 else v
def cos(a, b):
    if a is None or b is None: return 0.0
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    return float(a @ b) / (na * nb) if na > 1e-9 and nb > 1e-9 else 0.0
def mean_unit(vs):
    vs = [v for v in vs if v is not None]
    return unit(np.mean(vs, axis=0)) if vs else None
