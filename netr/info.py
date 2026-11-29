"""Findings (mechanism 3: one post type; a shared tool is a finding with its file attached), corrections (5: a refuted finding reaches its
author, its users and whoever read, ran or copied its linked public files; REFUTED-#id.txt lies next to them) and "can't be done" claims
as hypotheses (6: a finding, a progress note or a close / resolve reason asserting impossibility or a limitation stays an open hypothesis
until another agent's evidence confirms it; meanwhile it is not offered as a lead and closes nothing). `net post / show / search / get`."""
import base64, json, os, re, sys, threading
from . import core, embed, gateway as gwy
from .core import LOCK, log, short, cut, one_line, ago, ids_of, put_extra
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the directory that contains netr/: openidx (who read / ran / copied a public file)
import openidx

SUMMARY_MAX, DETAIL_MAX, ATTACH_N, ATTACH_MAX, SEARCH_N, FACT_CAP = 200, 1500, 3, 256 * 1024, 8, 20
HYP = re.compile(r"\b(can'?t|cannot|can not|can only|impossible|unreachable|not reachable|not possible|no way to|never (?:works|possible|reachable)|"
                 r"only (?:\w+ ){0,4}(?:exists?|are available|is available|available|are provided|is provided|provided|are supplied|supplied|possible|reachable|testable)\b|"
                 r"no (?:\w+ ){0,2}(?:is|are) (?:available|possible|reachable|testable)|\b(?:almost surely|most likely only|likely only|probably only|surely only)\b|"
                 r"\bhidden tests?\b[^.;\n]{0,60}?(?:=|\bonly\b|\bare (?:just|only)\b)|\blikely\b[^.;\n]{0,40}\b(?:hidden|judge|judged|tests?|suite)\b|"
                 r"\b(?:hidden|judge)\b[^.;\n]{0,40}\blikely\b|\bjudge\b[^.;\n]{0,15}(?:=|\bis\b|\bwants\b)|\bhidden[- ]suite\b)", re.I)
QUOTED = re.compile(r"(?<!\w)'[^']*'(?!\w)|\"[^\"]*\"|`[^`]*`|«[^»]*»")   # quoted text (a program's own messages) is not the poster's claim; an apostrophe inside a word (can't) is not a quote
IDX = None
PLK = threading.Lock()


def init():
    global IDX
    for k, v in (('mems', []), ('facts', []), ('hyps', {})): core.S.setdefault(k, v)
    for c, f in (('post', cmd_post), ('show', cmd_show), ('search', cmd_search), ('get', cmd_get)): core.command(c)(f)
    IDX = openidx.Index(None); core.every(core.C['pub_scan_s'], pub_loop, 'pub_loop')


def mem(i): S = core.S; return S['mems'][i - 1] if isinstance(i, int) and 0 < i <= len(S['mems']) else None
def add_mem(aid, typ, text, now, emb, **extra):
    m = {'id': len(core.S['mems']) + 1, 'author': aid, 'type': typ, 'text': text, 't': now, 'emb': emb, 'base': 0.3, 'uses': [], 'resolved_by': None,
         'refuted_by': None, 'refutes': None, 'resolves_ids': [], 'detail': '', 'files': [], 'sub': None, 'pub': []}
    m.update(extra); core.S['mems'].append(m); return m
def strength(m, now): return 0.0 if m.get('refuted_by') else m['base'] * 0.5 ** ((now - m['t']) / core.C['half_life_s']) + 0.2 * len({u['agent'] for u in m['uses']})
def use(aid, m, kind, now):
    from . import semantic
    m['uses'].append({'agent': aid, 'kind': kind, 't': now}); semantic.touch(core.agent(aid), m['emb'])
def summ(m): return cut(m['text'], 150 if m.get('type') == 'ask' else SUMMARY_MAX)
def update_facts(now):   # the findings other agents used, not refuted, strongest first (the search's global layer)
    fs = [m for m in core.S['mems'] if m['type'] == 'finding' and not m.get('refuted_by') and any(u['agent'] != m['author'] for u in m['uses'])]
    core.S['facts'] = [m['id'] for m in sorted(fs, key=lambda m: -strength(m, now))[:FACT_CAP]]


# ------------------------------------------------------------- 6: "can't be done" is a hypothesis
def claims_cannot(text): return bool(HYP.search(QUOTED.sub(' ', str(text or ''))))
def hypo_tag(m, now, key=None):   # (LOCK) a finding (or, with key D<n>, a progress note of the planner seat) asserting impossibility -> open hypothesis
    if not claims_cannot(m.get('text')): return False
    m['hypothesis'] = {'status': 'open', 't': round(now, 2)}; core.S['hyps'][key or m['id']] = {'status': 'open', 't': round(now, 2)}
    log('hypothesis', id=key or m['id'], author=m.get('author') or m.get('by')); return True
def hidden_hypo(m): return bool((m or {}).get('hypothesis')) and m['hypothesis'].get('status') in ('open', 'assigned', 'refuted')
def hypo_label(m): return ' (unverified hypothesis)' if hidden_hypo(m) else ''


# ------------------------------------------------------------- length rules, attachments
def split_summary(s, cap=SUMMARY_MAX):
    if len(s) <= cap: return s, ''
    ends = [x.end() for x in re.finditer(r'[.!?;](?=\s)', s[:cap + 1]) if x.end() >= 60]
    if ends: return s[:ends[-1]].rstrip(), s[ends[-1]:].strip()
    sp = s.rfind(' ', 0, cap)
    return (s[:sp].rstrip() + '…', '…' + s[sp + 1:].strip()) if sp >= 60 else (s[:cap - 1] + '…', '…' + s[cap - 1:])
def overlong(aid, kind, fields, ref=None):   # stored in full, shown cut: the reply's note ('' when everything fits)
    over = [(f, t, cap) for f, t, cap in fields if len(t) > cap]
    for f, t, cap in over: log('overlimit', agent=aid, kind=kind, field=f, chars=len(t), cap=cap)
    return (f"note: {'; '.join(f'the {f} is {len(t):,} chars: stored in full, shown cut' for f, t, _ in over)}"
            + (f' (`{ref}` prints it all)' if ref else '') + '. No need to rewrite; keep it shorter next time.') if over else ''
def check_files(files):
    if not isinstance(files, list) or len(files) > ATTACH_N: return None, f'error: at most {ATTACH_N} attachments; put related material into one file'
    out = []
    for f in files:
        try: data = base64.b64decode((f or {}).get('data') or '')
        except Exception: return None, 'error: bad attachment data'
        name = re.sub(r'[^A-Za-z0-9._-]', '_', os.path.basename(str((f or {}).get('name') or 'file'))).lstrip('.')[:80] or 'file'
        if len(data) > ATTACH_MAX: return None, f'error: attachment {name} is {len(data)} bytes, limit {ATTACH_MAX // 1024} KB'
        if core.A.tool_deny_regex and re.search(core.A.tool_deny_regex, data.decode('utf-8', 'replace'), re.M):
            return None, f'error: attachment {name} looks like a solution; the network shares findings, materials and tools, not solutions'
        while name in [n for n, _ in out]: name = '_' + name
        out.append((name, data))
    return out, None
def store_files(mid, files):
    d = f'{core.FILEDIR}/{mid}'; os.makedirs(d, exist_ok=True)
    for name, data in files: open(f'{d}/{name}', 'wb').write(data)
    return [{'name': n, 'size': len(d_)} for n, d_ in files]
def files_text(m): return ', '.join(f"{f['name']} ({f['size']:,} B)" for f in m['files']) + f" — `net get {m['id']}` writes them to net-files/{m['id']}/"


# ------------------------------------------------------------- `net post`
def cmd_post(aid, args):
    from . import board, inbox, semantic
    summary, detail = one_line(args.get('text')), str(args.get('detail') or '').strip()
    if args.get('type') not in (None, 'finding'): return f"error: every post is a finding: net post finding \"<summary>\" (to get work done by others: `net ask`)."
    explicit, err = pub_check(args.get('pub') or [])
    if err: return err
    att, uses, res = (args.get('attempt') or '').strip() or None, ids_of(args.get('uses')), ids_of(args.get('resolves'))
    toks = [t.lstrip('#') for t in re.split(r'[\s,;]+', str(args.get('refutes') or '').strip()) if t]
    if not all(t.isdigit() for t in toks): return 'error: --refutes <id>: the id of a finding or an ask; nothing was posted'
    ref = [int(t) for t in toks]
    with LOCK:
        kinds = {('ask' if board.is_ask(mem(i)) else 'finding') for i in ref or []}
        if 'finding' in kinds and not att: return 'error: --refutes <finding> needs --attempt <hash> (the probe that refutes it)'
        if not summary: return 'error: empty summary: net post finding "<summary>"' + (' (refuting an ask: the summary is your reason)' if 'ask' in kinds else '')
        sg = gwy.subgoals(); sub = (args.get('sub') or '').strip() or None
        if sub and not gwy.sub_get(sub, sg): return gwy.unknown_sub(sub, sg)
        sub = sub or board.default_sub(aid, sg)
        files, err = check_files(args.get('files') or [])
        if err: return err
        moved = 0
        if len(summary) > SUMMARY_MAX: moved = len(summary); summary, rest = split_summary(summary); detail = rest + ('\n' + detail if detail else '')
    e = embed.one(summary + ('\n' + detail if detail else '')); pre = inbox.held_vecs(aid)
    with LOCK:
        now = core.now(); a = core.agent(aid)
        if not a.get('reached'): a['reached'] = now; log('checkpoint', agent=aid)
        m = add_mem(aid, 'finding', summary, now, e, attempt=att, base=0.5 if att else 0.3, detail=detail, sub=sub,
                    refutes=next((i for i in ref or [] if mem(i)), None))
        note = overlong(aid, 'post', [('detail', detail, DETAIL_MAX)], ref=f"net show {m['id']} --full")
        if files: m['files'] = store_files(m['id'], files)
        hyp = hypo_tag(m, now)
        semantic.touch(a, e)
        msg = [f"ok: posted #{m['id']} (finding" + (f' on {sub}' if sub else '') + (f", {len(m['files'])} file(s): `net get {m['id']}`" if m['files'] else '') + ').'
               + (' It says something cannot be done: it stays an unverified hypothesis until another agent\'s evidence confirms it.' if hyp else '')
               + (f' Your summary was {moved} chars; the rest went into the detail.' if moved else '')]
        for i in uses:
            t = mem(i)
            if t: use(aid, t, 'explicit', now); msg.append(f'using #{i}.')
        for i in res: msg += resolve(aid, m, i, now)
        if not hyp: inbox.finding_related(aid, m, e, pre)
        log('post', agent=aid, id=m['id'], type='finding', sub=sub, attempt=att, uses=uses, resolves=res, refutes=ref or [], text=summary, detail=detail,
            chars=len(summary), detail_chars=len(detail), files=[f['name'] for f in m['files']], moved=moved, hypothesis=hyp)
        for i in ref or []:
            r = mem(i)
            if not r: continue
            if board.is_ask(r): msg.append(board.refute_ask(aid, r, m, now))
            else: r['refuted_by'] = m['id']; msg.append(f'refuted #{i} (its author and users get the correction).'); correct(m, r, now)
        update_facts(now)
    out = ' '.join(msg); extra = pub_link(aid, m, explicit)
    return (put_extra(out, extra) if extra else out) + ('\n' + note if note else '')
def resolve(aid, m, i, now):   # (LOCK) finding m answers item i; a "can't be done" answer closes nothing (mechanism 6)
    from . import board, inbox
    r = mem(i)
    if r is None or r is m: return []
    if board.is_ask(r) and board.live(r) and m.get('hypothesis'):
        board.item_hyp(r, 'cannot', aid, now, m['text']); m['resolves_ids'].append(i)
        return [f"#{i} stays open: your answer says it cannot be done, which is a hypothesis until another agent's evidence confirms it."]
    m['resolves_ids'].append(i); r['resolved_by'] = m['id']
    if board.is_ask(r) and board.live(r):
        tk = board.close(r, 'resolved', now, f"resolved by #{m['id']}", by=aid, ev='ask_resolved', post=m['id'], by_author=(aid == r['author']))
        who = sorted({r['author'], tk} - {None, aid} - ({r['author']} if r.get('plan_block') or r.get('carved') else set()))
    else: who = sorted({r['author']} | {u['agent'] for u in r['uses']} - {aid})
    for x in who: inbox.push(x, 'answer', f"#{m['id']} by {aid} resolves #{i} «{short(r['text'], 60)}»: «{short(m['text'], 140)}» (`net show {m['id']}`).", key=f"ans:{m['id']}:{i}")
    return [f"resolved #{i}" + (f"; {', '.join(who)} get your answer." if who else '.')]
def correct(m, r, now):   # (LOCK) finding m refutes r: its author, its users and the agents on its board hear it (its linked files' readers: pub_link)
    from . import inbox, semantic
    cl = semantic.mem_cluster(r); board = {b for b, c in core.S.get('clusters', {}).items() if cl >= 0 and c == cl and core.is_online(b)} if semantic.on() else set()
    for x in sorted(({r['author']} | {u['agent'] for u in r['uses']} | board) - {m['author']}):
        inbox.push(x, 'correction', f"CORRECTION: #{m['id']} by {m['author']} refutes #{r['id']} «{short(r['text'], 60)}», which you posted or used: «{short(m['text'], 140)}».",
                   key=f"corr:{m['id']}:{x}")


# ------------------------------------------------------------- show / search / get
def cmd_show(aid, args):
    from . import board
    now = core.now()
    with LOCK:
        s = str(args.get('id') or '0').lstrip('#')
        if not s.isdigit(): return f'error: net show takes a post or item number, e.g. `net show 12`; a sub-goal\'s file: `net file {s}`'
        i = int(s); m = mem(i); full = bool(args.get('full'))
        if not m: return f'error: no post or item #{i}'
        use(aid, m, 'implicit', now); log('show', agent=aid, id=i, full=full)
        if board.is_ask(m): return board.show(m, now, full)
        sh = (lambda s, cap: str(s or '')) if full else cut
        out = [f"#{i} finding{' REFUTED' if m.get('refuted_by') else ''}{hypo_label(m)} by {m['author']} {ago(m['t'], now)}"
               + (f" | refuted by #{m['refuted_by']}" if m.get('refuted_by') else '') + (f" | sub-goal {m['sub']}" if m.get('sub') else ''),
               f"summary: {sh(m['text'], SUMMARY_MAX)}"]
        if m.get('detail'): out.append(f"detail: {sh(m['detail'], DETAIL_MAX)}")
        if m['files']: out.append('files: ' + files_text(m))
        if m.get('pub'): out.append('public files: ' + ', '.join(m['pub']))
        return '\n'.join(out)
def cmd_search(aid, args):
    from . import board, semantic
    q = (args.get('q') or '').strip()
    if not q: return 'error: empty query'
    e = embed.one(q); now = core.now()
    with LOCK:
        cl = core.S.get('clusters', {}).get(aid, -1); allm = bool(args.get('all'))
        cand = [m for m in core.S['mems'] if allm or e is None or not semantic.on() or semantic.mem_cluster(m) == cl or m['id'] in core.S['facts'] or m['author'] == aid]
        score = (lambda m: embed.cos(e, m['emb'])) if e is not None else (lambda m: lexical(q, m))
        sc = sorted(cand, key=lambda m: (hidden_hypo(m), -(score(m) * (0.3 + min(strength(m, now), 3.0)))))[:SEARCH_N]
        log('search', agent=aid, q=q, all=allm, ids=[m['id'] for m in sc])
        if not sc: return 'nothing matches (try --all)'
        return '\n'.join(f"#{m['id']} {m['type']}{' REFUTED' if m.get('refuted_by') else (' ' + m['status'].upper() if board.is_ask(m) else '')} {m['author']} "
                         f"{ago(m['t'], now)}: {summ(m)}{hypo_label(m)}" + (' (+detail)' if m.get('detail') else '') + (f" (+{len(m['files'])} files)" if m['files'] else '') for m in sc)
def lexical(q, m):
    w = set(re.findall(r'\w+', q.lower())); t = set(re.findall(r'\w+', (m['text'] + ' ' + (m.get('detail') or '')).lower())); return len(w & t) / max(1, len(w))
def cmd_get(aid, args):
    try: i = int(str(args.get('id') or '0').lstrip('#'))
    except ValueError: return 'error: give an id, e.g. `net get 12`'
    with LOCK:
        m = mem(i)
        if not m or not m['files']: return f'#{i} has no attached files' if m else f'error: no post #{i}'
        out = {f['name']: base64.b64encode(open(f"{core.FILEDIR}/{i}/{f['name']}", 'rb').read()).decode() for f in m['files']}
        log('get', agent=aid, id=i, files=len(out)); return json.dumps({'id': i, 'dir': f'net-files/{i}', 'files': out})


# ------------------------------------------------------------- public files linked to findings (who read / ran / copied them hears a correction)
def host(p): return os.path.join(core.A.home, 'open', 'shared') + p[len(openidx.SHARED):]
def pub_check(lst, opt='--files'):
    out = []
    for raw in (lst if isinstance(lst, list) else [lst]):
        for x in str(raw or '').replace(',', ' ').split():
            p = openidx.clean(x) if x.startswith('/') else None
            if not p or p == openidx.SHARED: return None, f"error: {opt} takes public-area paths ({openidx.SHARED}/...): {x!r} is not one"
            out.append(p)
    return sorted(set(out)), None
def pub_users(r):
    out = {}
    for p in r.get('pub') or []:
        for ag, acts in IDX.users(p).items(): out.setdefault(ag, set()).update(acts)
    return out
def pub_scan():   # index new transcript lines; late readers of a refuted finding's files get the correction too
    from . import board, inbox
    with PLK:
        if IDX.run is None: IDX.run = board.run_dir()
        new = IDX.scan()
    if not new: return 0
    with LOCK:
        for m in core.S['mems']:
            r = mem(m['refutes']) if 'pub_readers' in m and isinstance(m.get('refutes'), int) else None
            if not r or r.get('refuted_by') != m['id']: continue
            for ag, acts in pub_users(r).items():
                if ag == m['author'] or ag in m['pub_readers']: continue
                m['pub_readers'].append(ag); log('refute_reader_late', refuted=r['id'], by=m['id'], agent=ag, acts=sorted(acts))
                inbox.push(ag, 'correction', f"CORRECTION: #{m['id']} refutes #{r['id']}, whose public files you read or ran: «{short(m['text'], 140)}».", key=f"corr:{m['id']}:{ag}")
    return len(new)
def pub_loop():
    n = pub_scan()
    if n:
        with LOCK: log('pub_index', new=n, paths=len(IDX.paths))
def pub_link(aid, m, explicit):   # after a post: link its public paths; a refuted finding with linked files: its readers hear it, markers
    from . import inbox
    r = None
    with LOCK:
        auto = [p for p in (openidx.clean(x.group(0)) for x in openidx.PATH_RE.finditer(m['text'] + '\n' + (m.get('detail') or ''))) if p and p != openidx.SHARED and p not in explicit]
        m['pub'] = sorted(set(explicit) | set(auto)); extra = []
        if m['pub']:
            miss = [p for p in m['pub'] if not os.path.exists(host(p))]
            log('pub_link', agent=aid, id=m['id'], files=m['pub'], explicit=explicit, auto=auto, missing=miss)
            extra.append(f"Linked {len(m['pub'])} public path(s) to #{m['id']}" + (f" ({len(miss)} not found yet)" if miss else '') + '; if it is refuted, whoever read, ran or copied them is told.')
        rr = mem(m['refutes']) if isinstance(m.get('refutes'), int) else None
        if rr and rr.get('refuted_by') == m['id'] and rr.get('pub'): r = rr
    if r is None: return ' '.join(extra)
    pub_scan()
    with LOCK:
        us = pub_users(r); m['pub_readers'] = sorted(ag for ag in us if ag != m['author'])
        line = f"#{r['id']} ({r['author']}: {summ(r)}) was refuted by #{m['id']} ({m['author']}): {summ(m)} | `net show {m['id']}`\n"
        for d in sorted({p if os.path.isdir(host(p)) else os.path.dirname(p) for p in r['pub']}):
            if d.startswith(openidx.SHARED + '/') and os.path.isdir(host(d)):
                f = os.path.join(host(d), f"REFUTED-#{r['id']}.txt")
                try: open(f + '.tmp', 'w').write(line); os.replace(f + '.tmp', f)
                except OSError: pass
        for ag in m['pub_readers']: inbox.push(ag, 'correction', f"CORRECTION: #{m['id']} refutes #{r['id']}, whose public files you read or ran: «{short(m['text'], 140)}».", key=f"corr:{m['id']}:{ag}")
        log('refute_files', refuted=r['id'], by=m['id'], agent=m['author'], files=r['pub'], users={k: sorted(v) for k, v in us.items()})
    return ' '.join(extra + [f"Its linked public file(s) were read, run or copied by {len(m['pub_readers'])} agent(s); they get the correction, and REFUTED-#{r['id']}.txt lies next to them."])
