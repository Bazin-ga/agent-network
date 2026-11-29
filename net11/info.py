"""The information layer: findings (the one post type) with evidence-driven strength, corrections and answers, the global layer,
general tips, length rules (targets shown, caps as a safety net, never a refusal), attachments, `net post / show / search / get`, the
tool library, and CORAL's attempts (config 'attempts'). --refutes targets are typed by the modules that own them (REFUTERS)."""
import base64, glob, json, os, re
from . import core, embed, gateway as gwy
from .core import LOCK, log, short, cut, one_line, ago, ids_of, put_extra

K_FACTS, FACT_CAP, SEARCH_N, N_CORR, N_ANS, N_TIPS, N_TOOLS = 3, 20, 8, 2, 2, 3, 2
SUMMARY_MAX, DETAIL_MAX, GENERAL_MAX, ATTACH_N, TOOL_MAX = 200, 1500, 150, 3, 256 * 1024
CREATE_BASE = {'finding': 0.3, 'ask': 0.3}
HINT = {'summary': 'at most 120 characters, one sentence, key point first', 'general summary': 'a tip of at most 100 characters',
        'detail': 'at most 4 short lines (about 500 characters; longer material in --attach)', 'task': 'the task in at most 15 words',
        'done': 'done in at most 12 words', 'why': 'why in a few words', 'file text': 'at most 600 characters in at most 6 short lines, the next step first',
        'close why': 'one short line'}
POST_HELP = ('net post finding "<summary: one short sentence, key point first, at most 120 characters>" [--detail "<at most 4 short lines>"] [--attach FILE]... '
             '[--sub ID] [--general] [--attempt <hash>] [--uses <ids>] [--resolves <ids>] [--refutes <id> --attempt <hash>]')
REFUTERS = []      # fn(token, sg) -> (kind, payload) or None, for the targets other modules own (asks, accepted results, case sets, ...)
TARGETS = {}       # kind -> module object with check(aid, items) -> (prepared, error) [optional], sub(payload), apply(aid, m, items, ctx) -> extra
HL = 2400.0


def init():
    global HL
    HL = core.A.half_life_min * 60 if hasattr(core.A, 'half_life_min') else 2400.0
    for k in ('mems', 'tools', 'facts'): core.S.setdefault(k, [])
    for k in ('attempts', 'edges'): core.S.setdefault(k, {})
    REFUTERS.clear(); TARGETS.clear()
    core.command('post')(cmd_post); core.command('show')(cmd_show); core.command('search')(cmd_search); core.command('get')(cmd_get)
    core.command('tool_add')(cmd_tool_add); core.command('tool_list')(cmd_tool_list); core.command('tool_get')(cmd_tool_get)


def decay(t, now): return 0.5 ** ((now - t) / HL)
def mem(i): S = core.S; return S['mems'][i - 1] if isinstance(i, int) and 0 < i <= len(S['mems']) else None
def add_mem(aid, typ, text, now, emb, attempt=None, cycles=None, base=None, resolves=None, refutes=None, resolves_ids=(), **extra):
    S = core.S
    m = {'id': len(S['mems']) + 1, 'author': aid, 'type': typ, 'text': text, 't': now, 'emb': emb, 'attempt': attempt, 'cycles': cycles,
         'base': CREATE_BASE[typ] if base is None else base, 'uses': [], 'resolved_by': None, 'refuted_by': None, 'resolves': resolves,
         'refutes': refutes, 'resolves_ids': list(resolves_ids), 'detail': '', 'files': [], 'sub': None, 'general': False, 'over': {}}
    m.update(extra); S['mems'].append(m); return m
def strength(m, now):
    if m.get('refuted_by'): return 0.0
    s = m['base'] * decay(m['t'], now)
    for u in m['uses']:
        if u.get('gain') is None: continue
        if u['kind'] == 'explicit': s += (1.0 if u['gain'] > 0 else 0.1) * decay(u['t2'], now)
        elif u['gain'] > 0: s += 0.5 * decay(u['t2'], now)
    return s
def use(a, m, kind, now):
    from . import semantic
    u = {'agent': a['id'], 'kind': kind, 't': now, 'gain': None, 't2': now}; m['uses'].append(u); a['pending'].append(u)
    semantic.touch(a, m['emb']); semantic.add_edge(a['id'], m['author'], now)
def refuted_item(m): return mem(m['refutes']) if isinstance(m.get('refutes'), int) else None
def affected(m):   # agents a correction directly concerns: the author and users of the refuted item, users of tools relying on it
    r = refuted_item(m)
    if not r: return set()
    out = {r['author']} | {u['agent'] for u in r['uses']}
    out |= {u['agent'] for t in core.S['tools'] if m['refutes'] in (t.get('deps') or []) for u in t['uses']}
    return out - {m['author']}
def concerns(m, aid, cl):   # affected, the refuted item is on aid's board, or aid used its linked public files
    from . import semantic
    r = refuted_item(m)
    return bool(r) and (aid in affected(m) or (cl >= 0 and semantic.mem_cluster(r) == cl) or aid in (m.get('pub_readers') or ()))
def answered(m, aid):   # m resolves an item aid authored, used or took (an ask's 'notify'); never the resolver itself
    if aid == m['author']: return False
    for i in m.get('resolves_ids') or []:
        r = mem(i)
        if r and (r['author'] == aid or any(u['agent'] == aid for u in r['uses']) or aid in (r.get('notify') or ())): return True
    return False
def update_facts(now):   # the global layer: findings used by another agent, not refuted, strongest first
    fs = [m for m in core.S['mems'] if m['type'] == 'finding' and not m.get('refuted_by') and any(u['agent'] != m['author'] for u in m['uses'])]
    core.S['facts'] = [m['id'] for m in sorted(fs, key=lambda m: -strength(m, now))[:FACT_CAP]]
def summ(m): return cut(m['text'], 150 if m.get('type') == 'ask' else GENERAL_MAX if m.get('general') else SUMMARY_MAX)


# ------------------------------------------------------------- CORAL's attempts (config 'attempts'; netd10o2..netd10w never read them)
def ingest_attempts():
    from . import files, semantic
    if not core.on('attempts'): return
    rd = files.run_dir(); d = rd and os.path.join(rd, '.coral', 'public', 'attempts')
    if not d or not os.path.isdir(d): return
    S, new = core.S, []
    for f in sorted(glob.glob(d + '/*.json')):
        h = os.path.basename(f)[:-5]
        if h in S['attempts']: continue
        try: at = json.load(open(f))
        except Exception: continue
        if at.get('status') != 'pending': new.append((at.get('timestamp', ''), h, at))
    for _, h, at in sorted(new):
        aid = at['agent_id']; real = (at.get('metadata') or {}).get('budget_class', 'real') == 'real'
        if at.get('score') is None or not real:
            with LOCK: core.agent(aid)['done'] += 1; S['attempts'][h] = {'skip': True, 'agent': aid}
            continue
        cyc, title = float(at['score']), (at.get('title') or '')[:300]
        ev = embed.one(title or 'attempt')
        with LOCK:
            now = core.now(); a = core.agent(aid); prev = a['best']; improved = prev is None or core.better(cyc, prev)
            a['best'] = cyc if improved else prev; a['evals'] += 1; a['done'] += 1; semantic.touch(a, ev)
            S['attempts'][h] = {'agent': aid, 'cycles': cyc, 'title': title, 't': now, 'improved': improved}
            gain = abs(prev - cyc) if (prev is not None and improved) else 0.0
            for u in a['pending']: u['gain'] = gain; u['t2'] = now
            a['pending'] = []
            for m in S['mems']:
                if m.get('attempt') == h and m.get('cycles') is None:
                    m['cycles'] = cyc
                    if m['type'] == 'finding': m['base'] = 1.0 if improved else 0.5
            log('attempt', agent=aid, hash=h, cycles=cyc, improved=improved, title=title)
def find_attempt(att):
    if not att: return None
    full = [h for h in core.S['attempts'] if h.startswith(att)]
    return full[0] if full else (att if len(att) >= 7 else None)


# ------------------------------------------------------------- length rules: stored in full, shown cut; a long summary is split
def split_summary(s, cap=SUMMARY_MAX):
    if len(s) <= cap: return s, ''
    ends = [m.end() for m in re.finditer(r'[.!?;](?=\s)', s[:cap + 1]) if m.end() >= 60]
    if ends: return s[:ends[-1]].rstrip(), s[ends[-1]:].strip()
    sp = s.rfind(' ', 0, cap)
    if sp >= 60: return s[:sp].rstrip() + '…', '…' + s[sp + 1:].strip()
    return s[:cap - 1] + '…', '…' + s[cap - 1:]
def overlong(aid, kind, fields, ref=None, moved=0):   # -> the reply's informational line ('' when everything fits); logs 'overlimit'
    parts, hints = [], []
    for f, t, cap in fields:
        if f == 'summary' and moved:
            log('overlimit', agent=aid, kind=kind, field=f, chars=moved, cap=cap, outcome='accepted_cut', split=True)
            parts.append(f'summary was {moved} chars; the rest moved to the detail'); hints.append(HINT[f]); continue
        if len(t) <= cap: continue
        log('overlimit', agent=aid, kind=kind, field=f, chars=len(t), cap=cap, outcome='accepted_cut')
        parts.append(f"{'the tip' if f == 'general summary' else 'the file' if f == 'file text' else 'the reason' if f == 'close why' else f} is {len(t):,} chars: "
                     "stored in full, shown cut" + (f' (`{ref}` prints it all)' if ref and f in ('detail', 'file text') else ''))
        hints.append(HINT[f])
    return (f"note: {'; '.join(parts)}. No need to rewrite; next time {', '.join(dict.fromkeys(hints))}.") if parts else ''
def check_files(files):   # attachments: at most ATTACH_N, each <= TOOL_MAX, never a solution file
    if not isinstance(files, list): return None, 'error: bad attachments'
    if len(files) > ATTACH_N: return None, f'error: at most {ATTACH_N} attachments ({len(files)} given); put related material into one file'
    out = []
    for f in files:
        try: data = base64.b64decode((f or {}).get('data') or '')
        except Exception: return None, 'error: bad attachment data'
        name = re.sub(r'[^A-Za-z0-9._-]', '_', os.path.basename(str((f or {}).get('name') or 'file'))).lstrip('.')[:80] or 'file'
        if len(data) > TOOL_MAX: return None, f'error: attachment {name} is {len(data)} bytes, limit {TOOL_MAX // 1024} KB'
        if core.A.tool_deny_regex and re.search(core.A.tool_deny_regex, data.decode('utf-8', 'replace'), re.M):
            return None, f'error: attachment {name} looks like a solution; the network shares findings, materials and tools, not solutions'
        while name in [n for n, _ in out]: name = '_' + name
        out.append((name, data))
    return out, None
def store_files(mid, files):
    d = f'{core.FILEDIR}/{mid}'; os.makedirs(d, exist_ok=True); out = []
    for name, data in files: open(f'{d}/{name}', 'wb').write(data); out.append({'name': name, 'size': len(data)})
    return out
def files_text(m): return ', '.join(f"{f['name']} ({f['size']:,} B)" for f in m['files']) + f" — `net get {m['id']}` writes them to net-files/{m['id']}/"


# ------------------------------------------------------------- `net post`
def classify(raw, sg):   # --refutes text -> ([(kind, payload)], error)
    out = []
    for tok in [t for t in re.split(r'[\s,;]+', str(raw or '').strip()) if t]:
        t = tok.lstrip('#'); hit = next((h for h in (f(t, sg) for f in REFUTERS) if h), None)
        if hit: out.append(hit)
        elif t.isdigit(): out.append(('finding', int(t)))
        else: return None, (f"error: --refutes {tok}: not a post or ask id, an accepted result (<sub>@<n>) or a set of validation cases "
                            "(<sub>:c<n>); nothing was posted")
    return out, None
def cmd_post(aid, args):
    from . import pub
    typ, summary, detail = args.get('type'), one_line(args.get('text')), str(args.get('detail') or '').strip()
    if args.get('open'): return 'error: `--open` is gone. To get work done by others use `net ask`; for a tip that matters to everyone use `--general`.'
    if typ != 'finding':
        return (f'error: {typ!r} is not a post type in this network: every post is a finding — {POST_HELP}. To get work done by others use '
                '`net ask`; a rule you verified is a finding with --attempt <hash>.')
    if args.get('same_as'): return core.REMOVED['confirm']
    explicit, err = pub.check(args.get('pub') or [])
    if err: return err
    att = (args.get('attempt') or '').strip() or None; general = bool(args.get('general'))
    uses, res = ids_of(args.get('uses')), ids_of(args.get('resolves'))
    with LOCK: sg = gwy.subgoals(); targets, err = classify(args.get('refutes'), sg)
    if err: return err
    kinds = {k for k, _ in targets}
    if 'finding' in kinds and not att: return 'error: --refutes needs --attempt <hash> (the probe that refutes it)'
    if not summary:
        return ('error: refuting an ask needs your reason as the summary: net post finding "<why the ask is wrong or not needed>" --refutes <id>'
                if 'ask' in kinds else 'error: empty summary: net post finding "<summary>"')
    prepared = {}
    for k in kinds - {'finding'}:   # checks that may ask the task interface (outside LOCK); an error posts nothing
        items = [p for kk, p in targets if kk == k]; chk = getattr(TARGETS[k], 'check', None)
        prepared[k], err = chk(aid, items) if chk else (items, None)
        if err: return err
    with LOCK:
        sg = gwy.subgoals(); sub = (args.get('sub') or '').strip() or None
        if sub and not gwy.sub_get(sub, sg): return gwy.unknown_sub(sub, sg)
        if not sub and not general: sub = default_sub(aid, targets, prepared, sg)
        a = core.agent(aid)
        if general and a.get('general_t') and core.now() - a['general_t'] < core.C['general_s']:
            nxt = int((core.C['general_s'] - (core.now() - a['general_t'])) / 60) + 1
            return (f"not posted: one --general tip per agent per {int(core.C['general_s'] / 60)} min; your next one is allowed in {nxt} min. "
                    'Post it now as a normal finding (without --general).')
        files, err = check_files(args.get('files') or [])
        if err: return err
        moved = 0
        if not general and len(summary) > SUMMARY_MAX:
            moved = len(summary); summary, rest = split_summary(summary); detail = rest + ('\n' + detail if detail else '')
    e = embed.one(summary + ('\n' + detail if detail else ''))
    with LOCK:
        from . import semantic
        now = core.now(); a = core.agent(aid); att = find_attempt(att)
        if not a.get('reached'): a['reached'] = now; log('checkpoint', agent=aid)
        cyc = core.S['attempts'].get(att, {}).get('cycles') if att else None
        base = ((1.0 if core.S['attempts'].get(att, {}).get('improved') else 0.5) if cyc is not None else 0.5) if att else None
        fref = [p for k, p in targets if k == 'finding']
        first = next((p for k, p in targets if k in ('finding', 'ask', 'split_no')), None)
        m = add_mem(aid, typ, summary, now, e, attempt=att, cycles=cyc, base=base, resolves=res[0] if res else None, refutes=first,
                    detail=detail, sub=sub, general=general)
        note = overlong(aid, 'post', [('general summary' if general else 'summary', summary, GENERAL_MAX if general else SUMMARY_MAX),
                                      ('detail', detail, DETAIL_MAX)], ref=f"net show {m['id']} --full", moved=moved)
        m['over'] = {f: n for f, n, cap in (('summary', moved, 0), ('general summary', len(summary) if general else 0, GENERAL_MAX), ('detail', len(detail), DETAIL_MAX)) if n > cap}
        if files: m['files'] = store_files(m['id'], files)
        if general: a['general_t'] = now
        semantic.touch(a, e)
        msg = [f"ok: posted #{m['id']} (finding" + (f' on {sub}' if sub else '') + (", GENERAL TIP: in everyone's GENERAL TIPS for "
               f"{int(core.C['general_s'] / 60)} min" if general else '') + (f", {len(m['files'])} file(s): `net get {m['id']}`" if m['files'] else '') + ').']
        for i in uses:
            t = mem(i)
            if t: use(a, t, 'explicit', now); msg.append(f'using #{i}.')
        for i in res: msg += resolve(aid, m, i, now)
        for i in fref:
            r = mem(i)
            if r is None: continue
            r['refuted_by'] = m['id']; msg.append(f'refuted #{i} (strength 0; the correction reaches the agents who used or depend on it, and its local board).')
        update_facts(now)
        log('post', agent=aid, id=m['id'], type=typ, sub=sub, general=general, attempt=att, uses=uses, resolves=res, refutes=fref, text=summary,
            detail=detail, chars=len(summary), detail_chars=len(detail), files=[f['name'] for f in m['files']], over=sorted(m['over']), moved=moved)
    out = ' '.join(msg)
    extra = pub.link(aid, m, explicit)
    if extra: out = put_extra(out, extra)
    tail = []
    for k in [k for k in ('ask', 'case', 'split_no', 'acc') if k in kinds]:
        x = TARGETS[k].apply(aid, m, prepared[k], {'text': summary, 'detail': detail})
        if x and k == 'acc': tail.append(x)
        elif x: out = put_extra(out, x)
    return out + ('\n' + note if note else '') + ''.join('\n' + t for t in tail)
def default_sub(aid, targets, prepared, sg):   # the sub-goal a post is about when it names none
    from . import readers, leases
    for k, p in targets:
        if k in ('case', 'split_no'): return TARGETS[k].sub(p)
    r = next(iter(readers.live(agent=aid)), None) if core.on('readers') else None
    if r and not leases.lease_of(aid, sg):
        it = r['item']; m = mem(int(it[1:])) if it.startswith('#') else None
        return m['sub'] if m else it
    for k, p in targets:
        if k in ('acc', 'ask'): return TARGETS[k].sub(p)
    p = gwy.piloted(aid, sg); return p[0] if p else None
def resolve(aid, m, i, now):   # m answers item i
    from . import asks
    r = mem(i)
    if r is None or r is m: return []
    if asks.is_ask(r) and asks.live(r):
        par = mem(r.get('parent')); r['notify'] = sorted({r['author'], r.get('taker'), par.get('taker') if par else None} - {None, aid})
        r['resolved_by'] = m['id']; m['resolves_ids'].append(i)
        asks.close(r, 'resolved', now, f"resolved by #{m['id']}", by=aid, ev='ask_resolved', post=m['id'], by_author=(aid == r['author']))
        return [f"resolved ask #{i}; {', '.join(r['notify']) or 'nobody else'} (author / taker / the parent's taker) and its users see your answer under ANSWERS."]
    if asks.is_ask(r):
        m['resolves_ids'].append(i); return [f"answered #{i} (it was already {r['status']}); its author and users see your answer under ANSWERS."]
    r['resolved_by'] = m['id']; m['resolves_ids'].append(i)
    return [f'resolved #{i}; its author and users see your answer under ANSWERS.']


# ------------------------------------------------------------- show / search / get
def cmd_show(aid, args):
    from . import asks, pub
    now = core.now()
    with LOCK:
        i = int(args['id']); m = mem(i); full = bool(args.get('full'))
        if not m: return f'error: no memory #{i}'
        use(core.agent(aid), m, 'implicit', now); log('show', agent=aid, id=i, full=full)
        if asks.is_ask(m): return asks.show(m, now, full) + pub.show_extra(m)
        sh = (lambda s, cap: str(s or '')) if full else cut
        out = [(f"#{i} {m['type']} {'REFUTED' if m.get('refuted_by') else ''} by {m['author']} {ago(m['t'], now)} | strength {strength(m, now):.2f}"
                + (f" | attempt {m['attempt'][:8]} {core.fmt_c(m['cycles'])}" if m.get('attempt') else '')
                + (f" | refuted by #{m['refuted_by']}" if m.get('refuted_by') else '') + (f" | resolved by #{m['resolved_by']}" if m.get('resolved_by') else '')
                + (f" | sub-goal {m['sub']}" if m.get('sub') else '') + (' | GENERAL TIP' if m.get('general') else '')),
               f"summary: {sh(m['text'], GENERAL_MAX if m.get('general') else SUMMARY_MAX)}"]
        if m.get('detail'): out.append(f"detail: {sh(m['detail'], DETAIL_MAX)}" + (f'\n(`net show {i} --full` prints the whole detail)' if not full and len(m['detail']) > DETAIL_MAX else ''))
        if m['files']: out.append('files: ' + files_text(m))
        return '\n'.join(out) + pub.show_extra(m)
def cmd_search(aid, args):
    from . import asks, semantic
    q = (args.get('q') or '').strip()
    if not q: return 'error: empty query'
    e = embed.one(q); now = core.now()
    with LOCK:
        cl = core.S.get('clusters', {}).get(aid, -1); allm = bool(args.get('all'))
        cand = [m for m in core.S['mems'] if (allm or e is None or semantic.mem_cluster(m) == cl or m['id'] in core.S['facts'] or m['author'] == aid)]
        score = (lambda m: embed.cos(e, m['emb'])) if e is not None else (lambda m: lexical(q, m))
        sc = sorted(cand, key=lambda m: -(score(m) * (0.3 + min(strength(m, now), 3.0))))[:SEARCH_N]
        log('search', agent=aid, q=q, all=allm, ids=[m['id'] for m in sc])
        if not sc: return 'no memories match (try --all)'
        return '\n'.join(f"#{m['id']} {m['type']}{' REFUTED' if m.get('refuted_by') else (' ' + m['status'].upper() if asks.is_ask(m) else '')} s={strength(m, now):.1f} "
                         f"{m['author']} {ago(m['t'], now)}: {summ(m)}" + (' (+detail)' if m.get('detail') else '') + (f" (+{len(m['files'])} files)" if m['files'] else '')
                         for m in sc)
def lexical(q, m):   # without semantic vectors: the share of the query's words in the post
    w = set(re.findall(r'\w+', q.lower())); t = set(re.findall(r'\w+', (m['text'] + ' ' + (m.get('detail') or '')).lower()))
    return len(w & t) / max(1, len(w))
def cmd_get(aid, args):
    try: i = int(str(args.get('id') or '0').lstrip('#'))
    except ValueError: return 'error: give an id, e.g. `net get 12`'
    with LOCK:
        m = mem(i)
        if not m: return f'error: no memory #{i}'
        if not m['files']: return f'#{i} has no attached files'
        out = {f['name']: base64.b64encode(open(f"{core.FILEDIR}/{i}/{f['name']}", 'rb').read()).decode() for f in m['files']}
        log('get', agent=aid, id=i, files=len(out))
        return json.dumps({'id': i, 'dir': f'net-files/{i}', 'files': out})


# ------------------------------------------------------------- the tool library (tools, not solutions; versions; refuted dependencies)
def tool_strength(t, now): return 0.3 * decay(t['t'], now) + sum((1.0 if u['gain'] > 0 else 0.0) * decay(u['t2'], now) for u in t['uses'] if u.get('gain') is not None)
def tools_near(vec, now, n):
    act = [t for t in core.S['tools'] if not t.get('superseded_by')]
    return sorted(act, key=lambda t: -(embed.cos(vec, t['emb']) * (0.5 + min(tool_strength(t, now), 3)) + (0 if vec is not None else tool_strength(t, now))))[:n] if act else []
def tool_line(t, now):
    bad = [i for i in t.get('deps', []) if (mem(i) or {}).get('refuted_by')]
    return (f"[T{t['id']}{(' v' + str(t['version'])) if t.get('version', 1) > 1 else ''}] {short(t['name'], 40)} · {short(t['purpose'], 110)}" + (f" · assumes: {short(t['assumes'], 50)}" if t['assumes'] else '')
            + f" · fetched {len(t['gets'])}x, followed by an improvement {sum(1 for u in t['uses'] if (u.get('gain') or 0) > 0)}x"
            + (f" · WARNING: relies on refuted finding(s) {', '.join('#' + str(i) for i in bad)} — may need an update" if bad else ''))
def cmd_tool_add(aid, args):
    name, purpose = (args.get('name') or '').strip(), (args.get('purpose') or '').strip()
    try: data = base64.b64decode(args.get('data') or '')
    except Exception: return 'error: bad file data'
    if not name or not purpose or not data: return 'error: need a file, --name and --purpose'
    if len(data) > TOOL_MAX: return f'error: tool larger than {TOOL_MAX // 1024} KB'
    if core.A.tool_deny_regex and re.search(core.A.tool_deny_regex, data.decode('utf-8', 'replace'), re.M): return 'error: the library holds tools, not solutions (this file looks like a solution)'
    e = embed.one(f"{name}: {purpose}. io: {args.get('io') or ''}. assumes: {args.get('assumes') or ''}")
    upd, deps, now = ids_of(args.get('updates')), ids_of(args.get('facts')), core.now()
    with LOCK:
        T = core.S['tools']; act = [t for t in T if not t.get('superseded_by')]
        old = T[upd[0] - 1] if upd and 0 < upd[0] <= len(T) else None
        if upd and not old: return f'error: no tool T{upd[0]}'
        if not old and not args.get('new') and len(act) >= 2 and e is not None:
            nn = [max(embed.cos(x['emb'], y['emb']) for y in act if y is not x) for x in act]; med = sorted(nn)[len(nn) // 2]
            near = sorted(act, key=lambda t: -embed.cos(e, t['emb']))[:2]
            if embed.cos(e, near[0]['emb']) >= med:
                return ('not added: similar tools exist: ' + '; '.join(f"T{t['id']} ({embed.cos(e, t['emb']):.2f}) {short(t['name'], 40)}: {short(t['purpose'], 70)}" for t in near)
                        + '. If yours improves or replaces one, re-add with --updates <id> (new version); if it is genuinely different, re-add with --new.')
        tid = len(T) + 1; fn = f"T{tid}-{re.sub(r'[^A-Za-z0-9._-]', '_', os.path.basename(args.get('filename') or 'tool'))}"
        open(f'{core.TOOLDIR}/{fn}', 'wb').write(data)
        T.append({'id': tid, 'author': aid, 'name': name, 'purpose': purpose, 'io': args.get('io') or '', 'assumes': args.get('assumes') or '',
                  'evidence': args.get('attempt') or '', 'file': fn, 'size': len(data), 't': now, 'emb': e, 'gets': [], 'uses': [], 'deps': deps,
                  'version_of': (old.get('version_of') or old['id']) if old else None, 'version': (old.get('version', 1) + 1) if old else 1})
        if old: old['superseded_by'] = tid
        log('tool_add', agent=aid, id=tid, name=name, size=len(data), updates=old['id'] if old else None, deps=deps)
        return f'ok: tool T{tid} added ({len(data)} bytes). Others see its card when it fits their work.'
def cmd_tool_list(aid, args):
    now = core.now()
    with LOCK: return '\n'.join(tool_line(t, now) for t in sorted((t for t in core.S['tools'] if not t.get('superseded_by')), key=lambda t: -tool_strength(t, now))) or '(library empty)'
def cmd_tool_get(aid, args):
    from . import semantic
    now = core.now()
    with LOCK:
        i = int(args['id']); T = core.S['tools']; t = T[i - 1] if 0 < i <= len(T) else None
        if not t: return f'error: no tool T{i}'
        a = core.agent(aid); u = {'agent': aid, 'kind': 'implicit', 't': now, 'gain': None, 't2': now}
        t['gets'].append(now); t['uses'].append(u); a['pending'].append(u); semantic.touch(a, t['emb'])
        log('tool_get', agent=aid, id=i)
        return json.dumps({'file': t['file'].split('-', 1)[1], 'data': base64.b64encode(open(f"{core.TOOLDIR}/{t['file']}", 'rb').read()).decode(),
                           'card': f"T{i} {t['name']}: {t['purpose']} | io: {t['io']} | assumes: {t['assumes']} | by {t['author']}"})
