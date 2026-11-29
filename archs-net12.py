# archs-net12.py — excerpt of coral-exp/archs.py as it was at 2026-11-19 19:30:52 UTC (the start of arc-net12-32): the ARCHS entry of
# ARCH net12, lines 308-319, verbatim. The launcher reads it (archs.py --sh): the netd (net11/netd11.py with --config net12, i.e.
# net11/config.py's configuration 'net12'), the net command (net11/bin/net11), the role prompt and the two heartbeats; paths are relative
# to the coral-exp root. The other keys are the launcher's (gateway token, gate, private notes, timeouts, the open workspace, the lease).
ARCHS = {
    # VERSION 12 = net12 (2026-11-19; spec research/agent-net-2026-11-13/net12-spec.md, report net12-prep.md, behaviour net11/net11-design.md 6):
    # net11g + ALLOCATION BY MARGINAL VALUE -- an item's value = share x value x p (p = expected progress per unit of effort now, from the counted
    # effort since its last progress); while untried items exist the write lease must be renewed (`net keep <item> "<reason>"`) or the writer is
    # moved to an untried item; stall by effort (30 writer-min by >= 2 writers); a lease passes to its queue after 20 min of the writer's effort
    # without progress; the opening plan (islands' opening without membership). Config net12 (net11/config.py), prompt net11/prompts/net12.md.
    # 2026-11-19 (clean-prep): net12 is task-agnostic -- its prompt and its checkpoint heartbeat (net12_reflect.md) carry no task text; what a task's
    # agents must know (its records, its checks before a delivery, what its sub-goals are) is in the task's own text: run net12 on the templates
    # that carry it (templates/arc3-25-n, templates/algotune-w-n). The plateau heartbeat net11_pivot.md has no task text and is shared.
    'net12': dict(netd='net11/netd11.py', netd_args='--direction max --check auto --config net12', cli='net11/bin/net11', prompt='net11/prompts/net12.md',
                  heartbeats=[{'name': 'reflect', 'every': 1, 'prompt': 'net11/prompts/net12_reflect.md'},
                              {'name': 'pivot', 'every': 5, 'trigger': 'plateau', 'prompt': 'net11/prompts/net11_pivot.md'}],
                  gw_token=True, gate=True, private=True, timeout=7200, fresh=False, gw_proxy=True, open=True, records='steps', reverify=True, lease=1200),
}
