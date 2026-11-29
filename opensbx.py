"""opensbx (net10o, 2026-11-16) — the open workspace's sandbox helper (spec research/agent-net-2026-11-13/open-net-spec.md items
1, 2 and 5). Runs OUTSIDE the sandboxes, as ubuntu, no root: called by bin/claude (area, args) and by netd10o (set).

  area ROOT                 create the public area ROOT/open/shared (general/ + one dir per sub-goal, ids from the run's
                            gateway /state) and ROOT/open/games (the game records). Idempotent.
  args ROOT RUN AGENT       bwrap arguments (NUL-separated) that a NEW sandbox of AGENT must get now: the masks of every
                            author whose blind check AGENT holds (from ROOT/kb/net/blind/AGENT.json) and, past the public
                            area's disk cap (ROOT/open/FULL), the public area read-only.
  set ROOT CHECKER [A,B]    record the authors CHECKER must not see (kb/net/blind/CHECKER.json; empty = none) and apply it to
                            every live sandbox of CHECKER. Prints one JSON line {ok, sandboxes, masked, open_files, err}.
  sync ROOT                 re-apply every recorded state to the live sandboxes (repair; prints JSON)
  public-ro ROOT on|off     the public area read-only (on) / writable (off) in every live sandbox and for new sessions
  status ROOT               the live sandboxes and their masks (JSON)

What an author's MATERIAL is (masked for a checker that holds the check of one of its candidates, from `net verify` until
the verdict, the lease's end or the candidate's end):
  RUN/agents/<author>                      its worktree, with .claude-home (transcripts, Claude state, handoff notes)
  /run/coral/open/notes/<author>           its notes and roles (kb/net-private/<author>)
  RUN/.coral/public/logs                   CORAL's session logs: the WHOLE directory (a log file per session appears
                                           whenever the author starts one; the other agents' transcripts stay readable in
                                           their .claude-home)
A mask is an empty read-only tmpfs mounted on the path. New sandboxes get it from bwrap (`--tmpfs P --remount-ro P`); live
sandboxes get it in their own mount namespace: a forked child joins the user namespace that owns the sandbox's mount namespace
(the launcher's uid owns it, so no root is needed) and the mount namespace, then mount(2) / umount2(2). The agent inside runs
in a nested user namespace without capabilities, so it cannot unmount a mask. The host and the other sandboxes are unaffected.

Live sandboxes: bin/claude writes ROOT/kb/sbx/<agent>/<launcher pid> (content: "<epoch> <the launcher's /proc starttime>")
right before it reads `args` and starts bwrap. A registry entry is the launcher only while that pid has that starttime (so
the probe path's exec into env / bwrap keeps it, a reused pid does not). Here: the launcher's bwrap child (pid 1 of the
sandbox, in its own mount namespace) is found from the process tree. A launcher registered less than START_S ago whose sandbox is not up yet is waited for (it may have read the old state);
an older one without a sandbox is between sessions and will read the new state when it starts one."""
import ctypes, fcntl, json, os, re, sys, time
START_S, WAIT_S = 15.0, 10.0
NS_GET_USERNS = 0xb701
MS_RDONLY, MS_NOSUID, MS_NODEV, MS_NOEXEC, MS_REMOUNT, MS_BIND = 1, 2, 4, 8, 32, 4096
MNT_DETACH = 2
OPEN_NOTES = '/run/coral/open/notes'
SHARED_IN = '/run/coral/open/shared'
SAFE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$')

def run_dir(root):   # RUN = the CORAL run dir (ROOT/results/NAME/kb-NAME/<timestamp>); None before CORAL created it
    name = os.path.basename(root.rstrip('/'))
    p = os.path.join(root, 'results', name, f'kb-{name}', 'latest')
    return os.path.realpath(p) if os.path.isdir(p) else None

def area(root):
    sh = os.path.join(root, 'open', 'shared'); os.makedirs(os.path.join(sh, 'general'), exist_ok=True)
    os.makedirs(os.path.join(root, 'open', 'games'), exist_ok=True)
    ids = []
    try:   # the sub-goal ids from the run's gateway (the same /state the netd reads); the secret never leaves this process
        import urllib.request
        port = open(os.path.join(root, 'kb', 'arcgw', 'port')).read().strip(); sec = open(os.path.join(root, 'kb', 'arcgw', 'secret')).read().strip()
        r = urllib.request.Request(f'http://127.0.0.1:{port}/state', headers={'X-Admin': sec})
        ids = [str(g.get('game')) for g in json.load(urllib.request.urlopen(r, timeout=10)).get('games', [])]
    except Exception as e: print(f'opensbx area: no sub-goal list ({type(e).__name__})', file=sys.stderr)
    made = [i for i in ids if SAFE.match(i) and i != 'general']
    for i in made: os.makedirs(os.path.join(sh, i), exist_ok=True)
    return made

def state_path(root, agent): return os.path.join(root, 'kb', 'net', 'blind', f'{agent}.json')
def read_state(root, agent):
    try: return [a for a in json.load(open(state_path(root, agent))).get('authors', []) if SAFE.match(a)]
    except (OSError, ValueError): return []
def write_state(root, agent, authors):
    p = state_path(root, agent); os.makedirs(os.path.dirname(p), exist_ok=True); tmp = p + '.tmp'
    json.dump({'authors': sorted(authors), 't': time.time()}, open(tmp, 'w')); os.replace(tmp, p)

def mask_paths(root, run, author):   # (sandbox path, host path that must exist for the mount point)
    out = []
    if run: out.append((os.path.join(run, 'agents', author), os.path.join(run, 'agents', author)))
    out.append((os.path.join(OPEN_NOTES, author), os.path.join(root, 'kb', 'net-private', author)))
    return out
def logs_path(run): return os.path.join(run, '.coral', 'public', 'logs') if run else None

def args(root, run, agent):
    a = []
    authors = [x for x in read_state(root, agent) if x != agent]
    for au in authors:
        for p, host in mask_paths(root, run, au):
            if os.path.isdir(host): a += ['--tmpfs', p, '--remount-ro', p]
    lp = logs_path(run)
    if authors and lp and os.path.isdir(lp): a += ['--tmpfs', lp, '--remount-ro', lp]
    if os.path.exists(os.path.join(root, 'open', 'FULL')): a += ['--remount-ro', SHARED_IN]
    return a

# ---------------------------------------------------------------- live sandboxes
def _stat(pid):
    try:
        s = open(f'/proc/{pid}/stat').read(); r = s.rindex(')')
        return s[s.index('(') + 1:r], int(s[r + 2:].split()[1])   # comm, ppid
    except (OSError, ValueError): return None, None
def _children(pid):
    try: return [int(x) for x in open(f'/proc/{pid}/task/{pid}/children').read().split()]
    except OSError:
        return [int(p) for p in os.listdir('/proc') if p.isdigit() and _stat(int(p))[1] == pid]
def _mntns(pid):
    try: return os.stat(f'/proc/{pid}/ns/mnt').st_ino
    except OSError: return None
def _starttime(pid):
    try:
        s = open(f'/proc/{pid}/stat').read(); return s[s.rindex(')') + 2:].split()[19]
    except (OSError, ValueError, IndexError): return None
def _cmd(pid):
    try: return open(f'/proc/{pid}/cmdline', 'rb').read().replace(b'\0', b' ').decode(errors='replace')
    except OSError: return ''

def sandbox_of(lpid):   # the sandbox init (bwrap's child, in its own mount namespace) of a launcher; None if not in a session
    me = _mntns(os.getpid())   # (the launcher itself after the probe path's exec, else its bwrap child; `env` is a passing stage)
    bw = [lpid] if _stat(lpid)[0] == 'bwrap' else [c for c in _children(lpid) if _stat(c)[0] == 'bwrap']
    for b in bw:
        for c in _children(b):
            ns = _mntns(c)
            # READY only once the sandbox init has started the command: bwrap sets up every mount and pivots the root before
            # it forks the payload; a namespace entered earlier is still being built (seen in test B3b: masks hit ENOENT)
            if ns and ns != me and _children(c): return c
    return None

def launchers(root, agent):
    d = os.path.join(root, 'kb', 'sbx', agent); out = []
    for f in (os.listdir(d) if os.path.isdir(d) else []):
        if f.endswith('.args') and f[:-5].isdigit() and not _starttime(int(f[:-5])):   # the launcher's args file (exec path: no EXIT trap)
            try: os.unlink(os.path.join(d, f))
            except OSError: pass
        if not f.isdigit(): continue
        lp = int(f)
        try: reg = open(os.path.join(d, f)).read().split(); t0 = os.stat(os.path.join(d, f)).st_mtime
        except OSError: continue
        alive = (_starttime(lp) == reg[1]) if len(reg) >= 2 else bool(_starttime(lp))
        if not alive:   # the launcher is gone (or its pid was reused)
            try: os.unlink(os.path.join(d, f))
            except OSError: pass
            continue
        out.append((lp, t0))
    return out

def live_sandboxes(root, agent):
    """[(launcher pid, sandbox pid)] of AGENT's sandboxes that run now; waits for one that is starting. A launcher that
    registered a start and has no sandbox after WAIT_S is reported as 'unverified' (the caller fails closed)."""
    found, unverified = [], []
    for lp, t0 in launchers(root, agent):
        c = sandbox_of(lp)
        if c is None and time.time() - t0 < START_S:
            t = time.time()
            # alive = the pid still has its start time (not /proc/<pid>/cmdline: it reads empty while the launcher exec()s into
            # env and bwrap, which ended this wait early in 2-3 % of the o10b race trials and left a starting sandbox unmasked)
            while c is None and time.time() - t < WAIT_S and _starttime(lp):
                time.sleep(0.02); c = sandbox_of(lp)
            if c is None and _starttime(lp): unverified.append(lp)
        if c is not None: found.append((lp, c))
    return found, unverified

def mountinfo(pid):   # [(mount point, fstype, options)] of the sandbox, in order (a later entry at the same point is on top)
    out = []
    for l in open(f'/proc/{pid}/mountinfo'):
        pre, post = l.rstrip('\n').split(' - ', 1); f = pre.split()
        out.append((f[4].replace('\\040', ' '), post.split()[0], f[5]))
    return out
def top(mi, p):
    t = [m for m in mi if m[0] == p]
    return t[-1] if t else None

def in_ns(pid, ops):   # run [(op, path, ...)] inside the sandbox's mount namespace (forked child); returns [errors]
    mf = os.open(f'/proc/{pid}/ns/mnt', os.O_RDONLY); uf = fcntl.ioctl(mf, NS_GET_USERNS)
    rfd, wfd = os.pipe(); child = os.fork()
    if child == 0:
        os.close(rfd); errs = []
        try:
            libc = ctypes.CDLL(None, use_errno=True)
            libc.mount.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_ulong, ctypes.c_char_p]
            os.setns(uf, os.CLONE_NEWUSER); os.setns(mf, os.CLONE_NEWNS)
            for op in ops:
                if op[0] == 'mask':
                    r = libc.mount(b'tmpfs', op[1].encode(), b'tmpfs', MS_RDONLY | MS_NOSUID | MS_NODEV | MS_NOEXEC, b'size=4k,mode=0555')
                elif op[0] == 'umount':
                    r = libc.umount2(op[1].encode(), MNT_DETACH)
                elif op[0] == 'remount':   # (remount, path, flags)
                    r = libc.mount(None, op[1].encode(), None, MS_REMOUNT | MS_BIND | op[2], None)
                else: r = -1
                if r != 0: e = ctypes.get_errno(); errs.append(f'{op[0]} {op[1]}: {os.strerror(e)}')
        except Exception as e: errs.append(f'{type(e).__name__}: {e}')
        os.write(wfd, json.dumps(errs).encode()); os._exit(0)
    os.close(wfd); data = b''
    while True:
        d = os.read(rfd, 65536)
        if not d: break
        data += d
    os.close(rfd); os.waitpid(child, 0); os.close(mf); os.close(uf)
    try: return json.loads(data or b'["no answer from the namespace child"]')
    except ValueError: return ['bad answer from the namespace child']

def open_files(pid, prefixes):   # processes of the sandbox with a cwd / open file under a masked path (they keep access)
    ns = _mntns(pid); hits = []
    for p in os.listdir('/proc'):
        if not p.isdigit() or _mntns(int(p)) != ns: continue
        links = []
        try: links.append(os.readlink(f'/proc/{p}/cwd'))
        except OSError: pass
        try: links += [os.readlink(f'/proc/{p}/fd/{fd}') for fd in os.listdir(f'/proc/{p}/fd')]
        except OSError: pass
        for l in links:
            if any(l == x or l.startswith(x + '/') for x in prefixes): hits.append({'pid': int(p), 'comm': _stat(int(p))[0], 'path': l})
    return hits

def apply_one(root, run, agent, pid, want):
    """Make the masks of one live sandbox equal WANT (a set of authors). Returns (masked authors after, errors, open files)."""
    mi = mountinfo(pid); ops, errs = [], []
    agents_dir = os.path.join(run, 'agents') if run else None
    known = set(os.listdir(agents_dir)) if agents_dir and os.path.isdir(agents_dir) else set()
    known |= set(want)
    for au in sorted(known):
        if au == agent or not SAFE.match(au): continue
        for p, host in mask_paths(root, run, au):
            t = top(mi, p); masked = bool(t and t[1] == 'tmpfs')
            if au in want and not masked and os.path.isdir(host): ops.append(('mask', p))
            if au not in want and masked:
                ops += [('umount', p)] * sum(1 for m in mi if m[0] == p and m[1] == 'tmpfs')
    lp = logs_path(run)
    if lp:
        t = top(mi, lp); masked = bool(t and t[1] == 'tmpfs')
        if want and not masked and os.path.isdir(lp): ops.append(('mask', lp))
        if not want and masked:   # only the masks on top of the read-only bind of the logs
            n = 0
            for m in reversed([m for m in mi if m[0] == lp]):
                if m[1] != 'tmpfs': break
                n += 1
            ops += [('umount', lp)] * n
    if ops: errs += in_ns(pid, ops)
    mi = mountinfo(pid)
    now = {au for au in known if au != agent and run and (top(mi, os.path.join(run, 'agents', au)) or ('', '', ''))[1] == 'tmpfs'}
    logs_ok = (not lp) or (not os.path.isdir(lp)) or (bool(want) == ((top(mi, lp) or ('', '', ''))[1] == 'tmpfs'))
    if now != set(a for a in want if run and os.path.isdir(os.path.join(run, 'agents', a))) or not logs_ok:
        errs.append(f'verify: masked {sorted(now)} want {sorted(want)} logs_ok {logs_ok}')
    prefixes = [p for au in want for p, _ in mask_paths(root, run, au)] + ([lp] if want and lp else [])
    return sorted(now), errs, (open_files(pid, prefixes) if want else [])

def set_masks(root, agent, authors):
    run = run_dir(root); want = {a for a in authors if a and a != agent and SAFE.match(a)}
    write_state(root, agent, want)   # first: a sandbox that starts from now on reads it (bin/claude registers before reading)
    sbx, unverified = live_sandboxes(root, agent)
    res = {'ok': True, 'checker': agent, 'authors': sorted(want), 'sandboxes': [], 'open_files': [], 'err': []}
    for lp, pid in sbx:
        try: masked, errs, of = apply_one(root, run, agent, pid, want)
        except Exception as e: masked, errs, of = None, [f'{type(e).__name__}: {e}'], []
        res['sandboxes'].append({'launcher': lp, 'pid': pid, 'masked': masked}); res['open_files'] += of
        if errs: res['ok'] = False; res['err'] += errs
    if unverified: res['ok'] = False; res['err'].append(f'sandbox start not found in time for launcher(s) {unverified}')
    return res

def public_ro(root, on):
    f = os.path.join(root, 'open', 'FULL')
    if on: open(f, 'w').write(f'{time.time()}\n')
    elif os.path.exists(f): os.unlink(f)
    res = {'ok': True, 'sandboxes': 0, 'err': []}
    d = os.path.join(root, 'kb', 'sbx')
    for agent in (os.listdir(d) if os.path.isdir(d) else []):
        sbx, _ = live_sandboxes(root, agent)
        for lp, pid in sbx:
            t = top(mountinfo(pid), SHARED_IN)
            if not t: continue
            keep = (MS_NOSUID if 'nosuid' in t[2].split(',') else 0) | (MS_NODEV if 'nodev' in t[2].split(',') else 0) | (MS_NOEXEC if 'noexec' in t[2].split(',') else 0)
            errs = in_ns(pid, [('remount', SHARED_IN, keep | (MS_RDONLY if on else 0))]); res['sandboxes'] += 1
            if errs: res['ok'] = False; res['err'] += errs
    return res

def status(root):
    run = run_dir(root); out = {}
    d = os.path.join(root, 'kb', 'sbx')
    for agent in sorted(os.listdir(d) if os.path.isdir(d) else []):
        for lp, t0 in launchers(root, agent):
            pid = sandbox_of(lp); ent = {'launcher': lp, 'sandbox': pid, 'want': read_state(root, agent)}
            if pid:
                mi = mountinfo(pid)
                ent['masked'] = sorted(a for a in (os.listdir(os.path.join(run, 'agents')) if run else [])
                                       if (top(mi, os.path.join(run, 'agents', a)) or ('', '', ''))[1] == 'tmpfs')
                ent['logs_masked'] = bool(run and (top(mi, logs_path(run)) or ('', '', ''))[1] == 'tmpfs')
                t = top(mi, SHARED_IN); ent['public_ro'] = bool(t and 'ro' in t[2].split(','))
            out.setdefault(agent, []).append(ent)
    return out

if __name__ == '__main__':
    a = sys.argv[1:]
    if not a: sys.exit(__doc__)
    cmd, root = a[0], os.path.realpath(a[1])
    if cmd == 'area': print(json.dumps({'subgoals': area(root)}))
    elif cmd == 'args':
        out = args(root, os.path.realpath(a[2]), a[3]); sys.stdout.write(''.join(x + '\0' for x in out))
    elif cmd == 'set': print(json.dumps(set_masks(root, a[2], (a[3] if len(a) > 3 else '').split(','))))
    elif cmd == 'sync':
        d = os.path.join(root, 'kb', 'net', 'blind'); res = {}
        for f in sorted(os.listdir(d) if os.path.isdir(d) else []):
            if f.endswith('.json'): ag = f[:-5]; res[ag] = set_masks(root, ag, read_state(root, ag))
        print(json.dumps(res))
    elif cmd == 'public-ro': print(json.dumps(public_ro(root, a[2] == 'on')))
    elif cmd == 'status': print(json.dumps(status(root), indent=1))
    else: sys.exit(__doc__)
