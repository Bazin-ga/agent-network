"""`net view` (the checkpoint digest: what you do and hold, the open items closest to your work, the sub-goals, the network's size, your
neighbours) and `net help`."""
import time
from . import core, gateway as gwy, prompt
from .core import LOCK, log, short, cut

HELP = """net commands (at checkpoints: after an eval or a delivery, or when you choose what to do next; syntax: net <cmd> ...):
  net view                                    your digest: what you hold, items for you, sub-goals, network size, neighbours
  net doing "<one line>"                      what you are doing now (others and the network see it)
  net claim "<what you are doing>"            claim in one step (an open item with that text or #id, else a new item from it); or a sub-goal id
  net take <id>   /   net drop <id>           take a free item (one at a time) / give it back
  net release <sub> "<handoff note>"          give back a sub-goal you write, with a note for the next writer
  net keep <item> "<reason>"                  keep an item the network asks you to renew (LEASE DUE)
  net post finding "<summary>" [--detail "..."] [--attach FILE]... [--files <public paths>] [--uses <ids>] [--resolves <ids>] [--refutes <id> --attempt <hash>]
                                              the one post type: what you learned, with evidence; a shared tool = a finding with its file attached
  net search "<query>" [--all]  |  net show <id> [--full]  |  net get <id>      find / read posts and items, fetch attached files
  net ask "<task>" --done "<deliverable + how to check it>" [--sub ID]   ask for work another agent can do   |   net asks   all live items
  net close <id> "<why>"                      withdraw your own ask
  net file <sub> [--set "<text>"]             the item file (next step first) the next writer receives
  net plan [--file plan.json]                 the opening plan (planners send theirs)
  net inbox                                   your unread network inbox (also shown after your tool calls)
  net sleep ["<note>"]                        go dormant (when the network suggests it), then end your turn
planner seat (one agent at a time, on a goal whose judge is hidden):
  net ledger [--uses]  |  net mark <kind> [<item>] ["<text>"] [--basis ...] [--area ...] [--tier ...] [--to ...] [--evidence ...] [--cmd ...]
  net report big|saturated|blocked-by <item> "<text>"  |  net object <decision id> "<reason>"   tell / object to the planner seat"""


def init(): core.command('view')(cmd_view); core.command('help')(lambda aid, args: prompt.render('help', HELP, prompt.off_set(core.C)))
def hold_line(h, now):   # the item you hold, in the same words on every item (a gated part too): it is done when you deliver with --resolves
    from . import info
    left = max(0, int((core.C['ask_lease_s'] - (now - h['lease_t'])) / 60))
    return (f"YOU WRITE ask #{h['id']} (lease {left}m left; `net take {h['id']}` renews): {info.summ(h)} — done: {cut(h['done'], 100)} · "
            f"deliver with `net post finding \"...\" --resolves {h['id']}` (--attach / --files what you made)")
def cmd_view(aid, args):
    with LOCK: return view(aid, core.now())
def view(aid, now):   # (LOCK)
    from . import board, deal, effort, info, plan, seat, semantic
    t0 = time.perf_counter(); S = core.S; semantic.maybe_recluster(now)
    me = core.agent(aid); me['views'] += 1; sg = gwy.subgoals()
    if sg: board.tick(now, sg)
    mine = board.lease_of(aid, sg, now) if sg and core.on('board') else None; h = board.held(aid)
    you = [f"== net view · {aid} · run minute {int((now - core.T0) / 60)} ==", f"YOU · doing: {short(me['doing'] or '(not set — use net doing)', 110)}"]
    if seat.duty_line(aid, now): you.append(seat.duty_line(aid, now))
    if h: you.append(hold_line(h, now))
    elif mine: g = gwy.sub_get(mine[1], sg); you.append(f"YOU WRITE {mine[1]}" + (f" (lease until {core.hhmm(board.until(g, now))})" if board.lease_gw(g) else '') + f"; `net release {mine[1]} \"<note>\"` gives it back.")
    d = S['deal'].get(aid)
    if mine and d and d.get('taken') and d['site'] in ('release', 'moved') and deal.stands(aid, d, now) and str(d['key']) == str(mine[1]):
        you.append(f"STARTING POINT: you write {deal.deal_name(d)} (taken for you so that agents who start together write different items) — start from it unless you have a clear reason not to.")
    if me.get('woken'): you.append(f"WOKEN {int((now - me['woken']) / 60)} min ago: there is more useful work than agents online."); me['woken'] = None
    you += plan.you_line(aid, now) + effort.you_lines(aid, now) + core.pop_news(aid, 'view')
    cands, st, on = deal.excess(sg, now) if sg else ([], None, core.online_agents())
    if aid in cands:
        you.append(f"DORMANCY SUGGESTED: {len(on)} agents are online for {st['useful']} useful slot(s) and you hold nothing. If you agree: post what you learned, run `net sleep` "
                   "and end your turn; you are woken when useful work appears. You decide."); me['suggested_t'] = now; log('sleep_suggested', agent=aid, online=len(on), useful=st['useful'])
    elif not mine and sg: you += deal.offer_lines(aid, now, sg)
    files = board.deliver_files(aid, now, 'view', sg)
    al = board.for_agent(aid, now, sg); body = []
    if al: body += ['ITEMS FOR YOU (open' + (', closest to your work' if semantic.on() else '') + ': `net take <id>`):'] + ['  ' + board.line(m, now, sg) for m in al]
    rows = [] if not sg else [g for g in sg if not gwy.open_item(g) and g['item'] != (mine or ('', ''))[1] and g['state'] not in gwy.DONE][:6]
    if rows: body += [f"SUB-GOALS ({sum(1 for g in sg if g['state'] in gwy.DONE)} done):"] + [
        f"  {g['item']} v={gwy.sub_value(g):.2f} · " + (f"written by {board.writer(g, now)}" if board.writer(g, now) else 'FREE' + (' (stalled)' if effort.stalled(g['item']) else ''))
        + f" · {gwy.wk('progress')} {g.get('progress')}/{g.get('progress_max') or '?'}" + (f" · file v{board.dossier(g['item'])['v']}" if board.dossier(g['item']) else '') for g in rows]
    if st and core.on('dormancy'): body.append(f"NETWORK SIZE: {len(on)} of {core.A.count} slots online, {sum(1 for a in S['agents'].values() if a.get('sleeping'))} dormant · useful slots {st['useful']}")
    nb = [] if gwy.task_hidden(sg) or not semantic.on() else semantic.neighbors(aid, now)
    if nb: body += ['NEIGHBORS:'] + semantic.neighbor_lines(nb)
    near = [] if gwy.task_hidden(sg) or not semantic.on() else semantic.near_findings(aid, now)
    if near: body += ['NEAR FINDINGS (closest to your work; `net search` finds more):'] + [f"  #{m['id']} {m['author']}: {info.summ(m)}" for m in near]
    out = '\n'.join(you + files + body)
    log('view', agent=aid, asks=[m['id'] for m in al], took=h['id'] if h else None, writes=mine[1] if mine and mine[0] == 'sub' else None, dormancy=aid in cands,
        neighbors=nb, facts=[m['id'] for m in near], files=len(files), chars=len(out), online=len(on), useful=st['useful'] if st else None, ms=round((time.perf_counter() - t0) * 1000, 2))
    return out
