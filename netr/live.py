"""Liveness by real activity (part of claims, mechanism 9). ACTIVE: in the last live_window_s its sessions made >= live_min_calls real tool
calls (a tool_use in its transcripts; API errors do not count), or the task interface logged a push of its, or a delivery of its was accepted.
STUCK: released for live_window_s and not active, or live_api_k API errors in a row; an agent whose transcripts were never found is never stuck.
A stuck agent's claim is released (an inbox line tells it), it is offered nothing and chosen for no role; activity makes it active again.
Events: stuck {agent, why, released, calls, api}, unstuck {agent, after_s}."""
import datetime, glob, json, os
from . import core
from .core import LOCK, log


def init(): core.S.setdefault('live', {'calls': {}, 'api': {}, 'push': {}, 'stuck': {}, 'off': {}, 'seen': {}, 'dirs': {}}); core.every(60, loop, 'live_loop')
def L(): return core.S['live']
def agent_dir(aid):   # the agent's worktree (by its .coral_agent_id under the run's results; a newer CORAL start wins)
    if aid not in L()['dirs']:
        for f in sorted(glob.glob(f'{core.A.home}/results/*/*/*/agents/*/.coral_agent_id'), key=os.path.getmtime):
            try: L()['dirs'][open(f).read().strip()] = os.path.dirname(f)
            except OSError: pass
    return L()['dirs'].get(aid)
def lines(path, key):   # (LOCK) the complete lines appended to path since the last read
    try: size = os.path.getsize(path)
    except OSError: return []
    o = L()['off'].get(key, 0); o = 0 if size < o else o
    if size == o: return []
    try:
        with open(path, 'rb') as fh: fh.seek(o); data = fh.read(size - o)
    except OSError: return []
    nl = data.rfind(b'\n')
    if nl < 0: return []
    L()['off'][key] = o + nl + 1; return data[:nl].split(b'\n')
def ts(s):
    try: return datetime.datetime.fromisoformat(str(s).replace('Z', '+00:00')).timestamp()
    except ValueError: return None
def scan(aid, now):   # (LOCK) aid's new transcript lines: real tool calls and API errors since the last real call
    d = agent_dir(aid)
    if not d: return
    calls = L()['calls'].setdefault(aid, []); fs = glob.glob(f'{d}/.claude-home/projects/*/*.jsonl')
    if fs: L()['seen'][aid] = True
    for f in fs + glob.glob(f'{d}/.claude-home/projects/*/*/subagents/*.jsonl'):
        for line in lines(f, f):
            try: e = json.loads(line)
            except ValueError: continue
            if not isinstance(e, dict): continue
            if (e.get('type') == 'system' and e.get('subtype') == 'api_error') or e.get('isApiErrorMessage'): L()['api'][aid] = L()['api'].get(aid, 0) + 1; continue
            m = e.get('message') or {}; t = ts(e.get('timestamp'))
            if t and e.get('type') == 'assistant' and isinstance(m.get('content'), list) and any(isinstance(b, dict) and b.get('type') == 'tool_use' for b in m['content']):
                calls.append(t); L()['api'][aid] = 0
    calls[:] = sorted(t for t in calls if now - t < core.C['live_window_s'])
def note(aid, now): L()['push'][aid] = max(L()['push'].get(aid, 0), now)   # (LOCK) an accepted delivery of aid
def real_calls(aid, now): return [t for t in L()['calls'].get(aid, []) if now - t < core.C['live_window_s']]
def active(aid, now): return len(real_calls(aid, now)) >= core.C['live_min_calls'] or now - L()['push'].get(aid, -1e18) < core.C['live_window_s']
def last_real(aid):
    c = L()['calls'].get(aid) or []; x = max(c[-1] if c else -1.0, L()['push'].get(aid, -1.0)); return x if x > 0 else None
def stuck(aid): return aid in L()['stuck']


def loop():
    with LOCK: tick(core.now())
def tick(now):   # (LOCK)
    from . import board, inbox
    if not core.on('board'): return
    for line in lines(f'{core.A.home}/gw/pushes.jsonl', '__push'):
        try: e = json.loads(line)
        except ValueError: continue
        if isinstance(e, dict) and e.get('agent') and isinstance(e.get('t'), (int, float)): note(e['agent'], e['t'])
    for aid in core.online_agents():
        scan(aid, now); st = L()['stuck'].get(aid)
        if not L()['seen'].get(aid) and not L()['push'].get(aid): continue
        api = L()['api'].get(aid, 0) >= core.C['live_api_k']
        dead = api or (now - (core.agent(aid).get('released') or now) >= core.C['live_window_s'] and not active(aid, now))
        if dead and not st:
            why = f"{L()['api'].get(aid, 0)} API errors in a row" if api else f"{len(real_calls(aid, now))} real tool calls in the last {int(core.C['live_window_s'] / 60)} min"
            L()['stuck'][aid] = {'t': now, 'why': why}; h = board.held(aid); rel = [h['id']] if h else []
            if h: board.reopen(h, now); log('drop', agent=aid, ask=h['id'], why='stuck')
            log('stuck', agent=aid, why=why, released=rel, calls=len(real_calls(aid, now)), api=L()['api'].get(aid, 0))
            if rel: inbox.push(aid, 'released', f"your claim on #{rel[0]} was released because your sessions show no real progress ({why}); when you continue, claim again.", key=f'stuck:{aid}:{round(now)}')
        elif st and not dead: L()['stuck'].pop(aid, None); log('unstuck', agent=aid, after_s=round(now - st['t']))
