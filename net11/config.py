"""The configurations of the net11 ARCHs: one dict per ARCH (switches and constants). An ablation is a new dict here (or `--set key=value`
at start), never a new netd file. Times in seconds. The NETD_* environment knobs of the netd10w test suites map onto these keys (tests
only: svc.sh starts the netd with a clean environment)."""
import json, os

BASE = dict(
    # switches (one mechanism each; see net11-design.md)
    semantic=True,       # positions, boards, NEIGHBORS, the `net doing` answer (the only users of the embedding service besides islands)
    attempts=False,      # read CORAL's attempts (best / evals, evidence strength); netd10o2 .. netd10w never read them (see CHANGELOG)
    pubfiles=True,       # public-area files linked to findings; asks with a public folder
    leases=True,         # write leases: one writer per item, take / release / queue / handover, worded refusals
    readers=True,        # reader work: verify (cases), probe, propose
    splits=True,         # splitting large deliverables
    deal=True,           # dealt starting points (taken as write leases at release) and offers
    reverify=True,       # refute -> re-verify -> roll back accepted results
    islands=False,       # islands (optional)
    check='auto',        # the blind-check slot: a fixed core part, NOT a switch: auto = on where judge attempts are limited (on / off: tests only)
    useful='all',        # useful slots: all (net10w's count) | tight (option A, a-spec.md: untried / hot / retry free items, writers, live readers, asked-for reader slots)
                         # | work (M0, m0-spec.md, the final staffing: free items worth doing, free asks, writers, live readers, asked-for reader slots)
    lookfirst=False,     # starting an item: STARTING POINT / NEXT ITEM / READER WORK end with a pointer to `net doing` (the related findings and
                         # tools of every item; net11g, research/agent-net-2026-11-13/arcdiag-prep.md); off: those lines are net11f's, byte for byte
    alloc='flat',        # the value of an item: flat (the task's remaining value; an ask's value) | marginal (net12: share x value_task x p,
                         # p = expected progress per unit of effort now; research/agent-net-2026-11-13/net12-spec.md 1)
    renew=False,         # net12: while untried items exist, a write lease is kept past renew_t_s of the writer's effort without progress only by
                         # `net keep <item> "<reason>"` (RENEW OR MOVE); otherwise the netd moves the writer to an untried item (net12-spec.md 2)
    renew_gw=True,       # renew: while a lease is DUE every write of its writer on the item (an action / reset, a judged delivery) is refused by the
                         # pass-through, not forwarded (net12-spec.md 2b); off: the LEASE DUE line only in views and news (tests)
    stall='count',       # count: 3 writers in a row without progress | effort (net12: counted writer effort >= stall_effort_s by >= 2 writers)
    handover='none',     # none | queue (net12: a sub-goal lease passes to its queue after queue_handover_s of the writer's effort without progress)
    plan=False,          # net12: the opening plan (islands' opening without membership: 3 planners propose, the last one synthesises)
    ctx_new_item=False,  # net12: an agent that starts a write lease on an item it never held is marked (RUN/kb/ctxrot/<agent>/mark); its launcher
                         # (bin/claude + ctxrot.py) moves it at once to a fresh session that starts from a handoff note for that item when its
                         # context is above ctx_new_item_tokens (net11/ctxmark.py; research/agent-net-2026-11-13/ctx-study.md, email 142)
    # constants
    lease_s=1200, lease_cap=2,             # the netd's own lease (interfaces without claims): the same rule as an interface that keeps leases (1200 s, cap 2)
    pilot_idle_s=900,                      # a holder of an exclusive item the interface keeps no lease for lapses after this long idle (= that interface's own idle limit)
    reader_cap=2, role_lease_s=1200,       # readers per item; a reader claim
    split_idle_s=1200, split_reask_s=1800, split_wait_s=900,
    tick_s=5, staff_s=60, deal_win_s=900,
    ask_lease_s=1200, ask_expire_s=3600, general_s=1800,
    check_lease_s=1200, check_wait_max_s=3600, refresh_s=300,
    reverify_rate_n=6, reverify_rate_s=1800, reverify_retry_s=120,
    pub_scan_s=45,
    useful_hot_s=1800,                     # useful='tight': a free item counts while its last accepted improvement is this recent (a-prep.md: calibration)
    is_openers=3, is_start=4, is_max=6, is_near=3, is_propose_s=480, is_synth_s=300, is_stall_s=1800, is_tick_s=10, is_snap_s=60,
    renew_t_s=720, renew_t_min_s=480, renew_t_max_s=1800, renew_grace_s=180,   # net12: T (the run's own p75 once it has 12 samples, clamped), the grace
    stall_effort_s=1800, stall_writer_min_s=300, stint_min_s=120,             # net12: stall by effort; a tenure counts from 120 s (and merges within it)
    queue_handover_s=1200,                                                     # net12: handover='queue'
    ctx_new_item_tokens=200000, ctx_new_item_gap_s=900,                        # net12: ctx_new_item's threshold (context tokens); at most one such rotation per agent per gap
)
CONFIGS = {
    'net11': dict(BASE),                      # = net10w minus the removed mechanisms
    'net11is': dict(BASE, islands=True),      # + islands
    'net11a': dict(BASE, useful='tight'),     # option A (a-spec.md): tighter useful slots, so that the late phase shrinks
    'net11f': dict(BASE, useful='work'),      # THE FINAL VERSION 11 (m0-spec.md): staffing M0, the work there is now; else = net11
    'net11g': dict(BASE, useful='work', lookfirst=True),   # net11f + look first (arcdiag-prep.md): the offer lines point to `net doing`; prompt net11g.md
    'net11gnd': dict(BASE, useful='work', lookfirst=True, deal=False),   # net11g without the dealer (retro, email 125): agents choose their items
                                             # themselves as in net10o2; a diagnostic ablation of the opening; prompt net11gnd.md
    'net12': dict(BASE, useful='work', lookfirst=True, alloc='marginal', renew=True, stall='effort', handover='queue', plan=True, ctx_new_item=True),
                                             # VERSION 12 = net11g + allocation by marginal value (net12-spec.md): item value share x value x p, the
                                             # write lease renewed while untried items exist, stall by effort, handover only to a queue, the opening
                                             # plan (no membership); prompt net12.md. 2026-11-19 (ctxrot-prep): + a fresh context for a new item
                                             # (ctx_new_item: above 200K tokens of context, an agent starting an item it never held rotates at once)
}
ENUM = {'useful': ('all', 'tight', 'work'), 'alloc': ('flat', 'marginal'), 'stall': ('count', 'effort'), 'handover': ('none', 'queue')}   # string keys with a fixed set of values (checked at start)
ENV = {'NETD_W_TICK_S': 'tick_s', 'NETD_W_ROLE_LEASE_S': 'role_lease_s', 'NETD_W_SPLIT_IDLE_S': 'split_idle_s', 'NETD_W_SPLIT_REASK_S': 'split_reask_s',
       'NETD_W_SPLIT_WAIT_S': 'split_wait_s', 'NETD_O9_DEAL_WIN_S': 'deal_win_s', 'NETD_W_STAFF_S': 'staff_s', 'NETD_W_READER_CAP': 'reader_cap',
       'NETD_W_PILOT_IDLE_S': 'pilot_idle_s', 'NETD_O9R_RATE_N': 'reverify_rate_n', 'NETD_O9R_RATE_S': 'reverify_rate_s', 'NETD_O9R_RETRY_S': 'reverify_retry_s',
       'NETD_IS_OPENERS': 'is_openers', 'NETD_IS_PROPOSE_S': 'is_propose_s', 'NETD_IS_SYNTH_S': 'is_synth_s', 'NETD_IS_STALL_S': 'is_stall_s',
       'NETD_IS_TICK_S': 'is_tick_s', 'NETD_LEASE_S': 'lease_s'}


def build(name, sets=(), args=None):
    if name not in CONFIGS: raise SystemExit(f'netd11: unknown config {name!r} (known: {", ".join(CONFIGS)})')
    c = dict(CONFIGS[name]); c['name'] = name
    for env, key in ENV.items():
        if os.environ.get(env): c[key] = type(BASE[key])(float(os.environ[env])) if isinstance(BASE[key], (int, float)) else os.environ[env]
    if args is not None:   # the netd10 command-line knobs, when given
        for opt, key, f in (('ask_lease_min', 'ask_lease_s', 60), ('ask_expire_min', 'ask_expire_s', 60), ('general_min', 'general_s', 60),
                            ('lease_min', 'check_lease_s', 60), ('check_wait_max_min', 'check_wait_max_s', 60), ('refresh_s', 'refresh_s', 1), ('pub_scan_s', 'pub_scan_s', 1)):
            v = getattr(args, opt, None)
            if v is not None: c[key] = v * f
        if getattr(args, 'check', None): c['check'] = args.check
    for kv in sets:
        k, v = kv.split('=', 1)
        if k not in BASE: raise SystemExit(f'netd11: --set {k}: unknown key')
        if k in ENUM: v = v[1:-1] if len(v) > 1 and v[0] == v[-1] == '"' else v   # `--set useful=tight` (bare) or useful="tight" (JSON)
        c[k] = json.loads(v) if v not in ('auto', 'on', 'off') and k not in ENUM else v
    for k, allowed in ENUM.items():
        if c[k] not in allowed: raise SystemExit(f'netd11: {k}={c[k]!r}: one of {", ".join(allowed)}')
    if c['plan'] and c['islands']: raise SystemExit('netd11: plan and islands exclude each other (plan = the islands\' opening without membership)')
    return c
