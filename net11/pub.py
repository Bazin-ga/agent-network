"""Public-area files linked to findings (config 'pubfiles'): `--files <public paths>` and every public path named in a finding are
linked to it; openidx scans the agents' transcripts (outside the sandbox) for who read, ran or copied them; when the finding is refuted
those agents get the correction too (later readers as well) and REFUTED-#<id>.txt is written next to the files. Asks can point to a
public folder (`--dir`)."""
import os, sys, threading
from . import core
from .core import LOCK, log

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # coral-exp: openidx (shared, read-only use)
import openidx

PUB_IN = openidx.SHARED
IDX = None
PLK = threading.Lock()


def init():
    global IDX
    IDX = openidx.Index(None)
    if core.on('pubfiles'): core.every(lambda: core.C['pub_scan_s'], loop, 'pub_loop')


def host(p): return os.path.join(core.A.home, 'open', 'shared') + p[len(PUB_IN):]
def paths_in(text): return [p for p in (openidx.clean(m.group(0)) for m in openidx.PATH_RE.finditer(text or '')) if p and p != PUB_IN]
def check(lst, opt='--files'):   # -> (sorted public paths, None) or (None, error)
    out = []
    for raw in (lst if isinstance(lst, list) else [lst]):
        for x in str(raw or '').replace(',', ' ').split():
            p = openidx.clean(x) if x.startswith('/') else None
            if not p or p == PUB_IN: return None, f"error: {opt} takes public-area paths ({PUB_IN}/<sub-goal or general>/...): {x!r} is not one"
            out.append(p)
    return sorted(set(out)), None
def check_dir(d):   # an ask's material folder -> (path or None, error or None)
    if not d: return None, None
    ps, err = check([d], '--dir')
    if err: return None, err
    if not os.path.isdir(host(ps[0])): return None, f'not posted: {ps[0]} is not a folder of the public area yet; put the material there first (mkdir -p {ps[0]})'
    return ps[0], None
def users(r):   # agent -> acts, over all public paths linked to r
    out = {}
    for p in r.get('pub') or []:
        for ag, acts in IDX.users(p).items(): out.setdefault(ag, set()).update(acts)
    return out
def scan():   # index new transcript lines; late readers of refuted, linked files get the correction too
    from . import files, info
    with PLK:
        if IDX.run is None: IDX.run = files.run_dir()
        new = IDX.scan()
    if not new: return 0
    with LOCK:
        for m in core.S['mems']:
            if 'pub_readers' not in m: continue
            r = info.refuted_item(m)
            if not r or r.get('refuted_by') != m['id']: continue
            for ag, acts in users(r).items():
                if ag == m['author'] or ag in m['pub_readers']: continue
                m['pub_readers'].append(ag); log('refute_reader_late', refuted=r['id'], by=m['id'], agent=ag, acts=sorted(acts))
    return len(new)
def loop():
    n = scan()
    if n:
        with LOCK: log('pub_index', new=n, paths=len(IDX.paths), agents=len({a for v in IDX.paths.values() for a in v}))
def markers(r, m):   # REFUTED-#<id>.txt in every folder that holds a path linked to the refuted finding
    from .info import summ
    line = (f"#{r['id']} ({r['author']}{', ' + r['sub'] if r.get('sub') else ''}: {summ(r)}) was refuted by #{m['id']} ({m['author']}): "
            f"{summ(m)} | it linked: {', '.join(r['pub'])} | `net show {m['id']}`\n")
    out = []
    for d in sorted({p if os.path.isdir(host(p)) else os.path.dirname(p) for p in r['pub']}):
        h = host(d)
        if d == PUB_IN or not d.startswith(PUB_IN + '/') or not os.path.isdir(h): continue
        f = os.path.join(h, f"REFUTED-#{r['id']}.txt")
        try: open(f + '.tmp', 'w').write(line); os.replace(f + '.tmp', f); out.append(f"{d}/REFUTED-#{r['id']}.txt")
        except OSError as e: log('bg_error', err=f'marker {d}: {type(e).__name__}: {e}'[:200])
    return out
def link(aid, m, explicit):   # after a post: link its public paths; if it refutes a finding with linked files, tell their readers
    from . import info
    if not core.on('pubfiles'): return ''
    extra, r = [], None
    with LOCK:
        auto = [p for p in paths_in(m['text'] + '\n' + (m.get('detail') or '')) if p not in explicit]
        m['pub'] = sorted(set(explicit) | set(auto))
        if m['pub']:
            miss = [p for p in m['pub'] if not os.path.exists(host(p))]
            log('pub_link', agent=aid, id=m['id'], files=m['pub'], explicit=explicit, auto=auto, missing=miss)
            extra.append(f"Linked {len(m['pub'])} public path(s) to #{m['id']}" + (f" ({len(miss)} not found yet)" if miss else '')
                         + '; if it is refuted, whoever read, ran or copied them is told.')
        rr = info.mem(m['refutes']) if isinstance(m.get('refutes'), int) else None
        if rr and rr.get('refuted_by') == m['id'] and rr.get('pub') and not rr.get('type') == 'ask': r = rr
    if r is not None:
        scan()
        with LOCK:
            us = users(r); aff = info.affected(m)
            m['pub_readers'] = sorted(ag for ag in us if ag != m['author'])
            mk = markers(r, m)
            log('refute_files', refuted=r['id'], by=m['id'], agent=m['author'], files=r['pub'], users={k: sorted(v) for k, v in us.items()},
                notified=sorted(set(m['pub_readers']) - aff), already=sorted(set(m['pub_readers']) & aff), markers=mk)
            who = m['pub_readers']
        extra.append(f"Its linked public file(s) were read, run or copied by {len(who)} agent(s){': ' + ', '.join(who) if who else ''}; they see "
                     f"the correction too, and REFUTED-#{r['id']}.txt now lies next to the file(s).")
    return ' '.join(extra)
def show_extra(m):
    out = f"\nmaterial folder: {m['dir']}" if m.get('dir') else ''
    return out + (f"\npublic files: {', '.join(m['pub'])}" if m.get('pub') else '')
def view_marks(aid, corr):   # CORRECTIONS lines that reach aid through linked public files say so
    from .info import affected
    return {m['id'] for m in corr if aid in (m.get('pub_readers') or ()) and aid not in affected(m)}
