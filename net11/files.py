"""Sub-goal files (dossiers): `net file <sub> [--set] [--full]` (its current and earlier writers rewrite it; versions kept); the SUB-GOAL
FILE block (the file, the handoff note, the sub-goal's top findings and live asks, <= 2,000 chars, plus the lines other mechanisms add)
goes to whoever writes the sub-goal ONCE per file version / handoff note (its next view or `net` reply); otherwise a one-line stub."""
import os, re
from . import core, gateway as gwy
from .core import LOCK, log, short, cut

FILE_TEXT_MAX, BLOCK_MAX, NOTE_MAX, N_STUB_ASKS = 1200, 2000, 200, 2


def init():
    for k, v in (('dossiers', {}), ('pilots_ever', {}), ('fseen', {}), ('last_pilot', {})): core.S.setdefault(k, v)
    core.command('file')(cmd_file)


def run_dir():   # the CORAL run directory (agents' worktrees, transcripts, attempts)
    p = os.path.join(core.A.home, 'results', core.A.name, f'kb-{core.A.name}', 'latest')
    return os.path.realpath(p) if os.path.isdir(p) else None
def dossier(k): vs = core.S['dossiers'].get(k) or []; return vs[-1] if vs else None
def note_pilots(sg):   # who has written each sub-goal (the file permission)
    for g in sg:
        if g.get('holder'): core.S['pilots_ever'].setdefault(g['item'], set()).add(g['holder'])
def note_key(g): return ' '.join(str((g or {}).get('handoff_note') or '').split())[:300]
def unseen(aid, g):
    d = dossier(g['item']); fs = core.S['fseen'].get((aid, g['item'])) or {'v': 0, 'note': ''}; nk = note_key(g)
    return (d is not None and d['v'] > fs['v']) or (bool(nk) and nk != fs['note'])
def mark_seen(aid, k, v=None, note=None):
    fs = core.S['fseen'].setdefault((aid, k), {'v': 0, 'note': ''})
    if v is not None: fs['v'] = max(fs['v'], v)
    if note is not None: fs['note'] = note
def note_releases(sg):   # a writer that released a sub-goal wrote its handoff note: that note counts as received by it
    for g in sg:
        k, p, last = g['item'], g.get('holder'), core.S['last_pilot'].get(g['item'])
        if last and '@' not in last and not p and last != p: mark_seen(last, k, note=note_key(g))
        core.S['last_pilot'][k] = p
def _insert(L, add, dr):   # lines under the head; the block stays within BLOCK_MAX (trailing findings / asks go first)
    L[1:1] = add
    while len('\n'.join(L)) > BLOCK_MAX and len(L) > 3 and re.match(r'\s+(#\d+|ask )', L[-1]): L.pop(); dr += 1
    return dr
def block(aid, g, now, sg):   # -> (text, version, dropped, ids of the findings in it)
    from . import asks, info
    k = g['item']; d = dossier(k)
    head = (f"SUB-GOAL FILE {k} (v{d['v']}, updated by {'you' if d['author'] == aid else d['author']}, {int((now - d['t']) / 60)} min ago; sent once, "
            f"`net file {k}` re-reads it):" if d else f'SUB-GOAL FILE {k} (no file yet; write it with `net file {k} --set "<next step first, at most 600 characters>"`):')
    parts = {'file': ['  ' + cut(d['text'], FILE_TEXT_MAX).replace('\n', '\n  ')] if d else [],
             'note': [f"  handoff note: {short(g['handoff_note'], NOTE_MAX)}"] if (g.get('handoff_note') or '').strip() else [],
             'post': [f"  #{m['id']} s={info.strength(m, now):.1f} {m['author']}: {info.summ(m)}" for m in
                      sorted((m for m in core.S['mems'] if m['type'] == 'finding' and m.get('sub') == k and not m.get('refuted_by')), key=lambda m: -info.strength(m, now))[:3]],
             'ask': ['  ask ' + asks.line(m, now, sg, aid, status=True) for m in sorted((m for m in asks.live_asks() if m['sub'] == k), key=lambda m: -asks.priority(m, now, sg))[:3]]}
    text = lambda: '\n'.join([head] + parts['file'] + parts['note'] + parts['post'] + parts['ask'])
    dr = 0
    for kind in ('post', 'ask', 'note'):
        while len(text()) > BLOCK_MAX and parts[kind]: parts[kind].pop(); dr += 1
    if len(text()) > BLOCK_MAX and parts['file']: parts['file'] = [parts['file'][0][:max(0, len(parts['file'][0]) - (len(text()) - BLOCK_MAX) - 1)] + '…']
    from . import leases, reverify
    L = text().split('\n')
    for add in (reverify.block_mark(aid, g, now) if core.on('reverify') else [], leases.block_lines(aid, g, now)):   # w's lines end up above the mark
        if add: dr = _insert(L, add, dr)
    ps = {int(re.match(r'\s+#(\d+)', l).group(1)) for l in L if re.match(r'\s+#(\d+) s=', l)}
    return '\n'.join(L), (d['v'] if d else 0), dr, ps
def stub(aid, g, now, sg):   # the view's one-line reminder of a file already received (+ up to 2 live asks)
    from . import asks
    k = g['item']; d = dossier(k)
    head = (f"SUB-GOAL FILE {k}: file v{d['v']} ({'you' if d['author'] == aid else d['author']}, {int((now - d['t']) / 60)}m ago) · `net file {k}` to re-read" if d
            else f'SUB-GOAL FILE {k}: no file yet · write it with `net file {k} --set "<next step first, at most 600 characters>"`')
    return [head] + ['  ask ' + asks.line(m, now, sg, aid, status=True) for m in sorted((m for m in asks.live_asks() if m['sub'] == k), key=lambda m: -asks.priority(m, now, sg))[:N_STUB_ASKS]]
def deliver(aid, now, via, sg=None):   # (LOCK) the blocks of the sub-goals aid writes that it has not received -> [(sub, text, v, dropped, ids)]
    sg = gwy.subgoals() if sg is None else sg; out = []
    for g in sg:
        if g.get('holder') != aid or not unseen(aid, g): continue
        txt, v, dr, ps = block(aid, g, now, sg); mark_seen(aid, g['item'], v, note_key(g))
        log('file_delivered', agent=aid, sub=g['item'], version=v, via=via, chars=len(txt), dropped=dr, note=bool(note_key(g)))
        out.append((g['item'], txt, v, dr, ps))
    return out


def cmd_file(aid, args):
    from .info import overlong
    k = str(args.get('sub') or '').strip(); text = args.get('set'); now = core.now()
    with LOCK:
        sg = gwy.subgoals(); note_pilots(sg); g = gwy.sub_get(k, sg)
        if not k or g is None: return gwy.unknown_sub(k, sg) if k else 'error: net file <sub> [--set "<text>"]'
        if text is None:
            d = dossier(k); full = bool(args.get('full')); log('file_read', agent=aid, sub=k, version=d['v'] if d else 0, full=full)
            if g.get('holder') == aid: mark_seen(aid, k, d['v'] if d else 0, note_key(g))
            hn = f"\nhandoff note: {g['handoff_note']}" if (g.get('handoff_note') or '').strip() else ''
            out = ((f'(no file for {k} yet; its pilot writes one with `net file {k} --set "<next step first, at most 600 characters>"`)' + hn) if not d else
                   (f"SUB-GOAL FILE {k} v{d['v']} (updated by {d['author']}, {int((now - d['t']) / 60)} min ago; {len(core.S['dossiers'][k])} version(s)):\n"
                    + (d['text'] if full else cut(d['text'], FILE_TEXT_MAX)) + (f'\n(`net file {k} --full` prints all {len(d["text"]):,} chars)' if not full and len(d['text']) > FILE_TEXT_MAX else '') + hn))
        else:
            text = str(text).strip()
            if not text: return f'error: empty text: net file {k} --set "<text>"'
            if g.get('holder') != aid and aid not in core.S['pilots_ever'].get(k, ()):
                gwy.refresh(); sg = gwy.subgoals(); note_pilots(sg); g = gwy.sub_get(k, sg) or g   # a claim made in the last seconds
                if g.get('holder') != aid and aid not in core.S['pilots_ever'].get(k, ()):
                    return (f"error: only the current pilot of {k} ({g.get('holder') or 'nobody'}) and agents who piloted it before can rewrite its file; "
                            f'post a finding with --sub {k} instead, or `net ask` its pilot for work')
            note = overlong(aid, 'file', [('file text', text, FILE_TEXT_MAX)], ref=f'net file {k} --full')
            vs = core.S['dossiers'].setdefault(k, []); vs.append({'v': len(vs) + 1, 'text': text, 'author': aid, 't': now, 'over': len(text) > FILE_TEXT_MAX})
            mark_seen(aid, k, len(vs))
            log('file_set', agent=aid, sub=k, version=len(vs), chars=len(text), over=len(text) > FILE_TEXT_MAX, **gwy.wire(holder=g.get('holder') == aid))
            return f'ok: the file of {k} is now v{len(vs)} ({len(text)} chars); whoever pilots {k} next receives it once (SUB-GOAL FILE).' + ('\n' + note if note else '')
    from . import reverify
    add = reverify.file_lines(aid, k, now) if core.on('reverify') else []
    return out + ('\n' + '\n'.join(add) if add else '')
