"""netd — the network's coordination server: python3 -I netr/netd.py --home RUN --name NAME --count N --port PORT [--embed URL] ..."""
import argparse, base64, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the directory that contains netr/, so that `netr` is a package (-I drops the script dir)
import numpy as np
from netr import core, gateway, embed, info, inbox, semantic, board, live, deal, effort, plan, seat, ctx, view

MODULES = (info, inbox, semantic, effort, board, live, deal, plan, seat, ctx, view)   # effort before board: its pass-through hook comes first


def args(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--home', required=True); ap.add_argument('--name', required=True); ap.add_argument('--port', type=int, required=True)
    ap.add_argument('--count', type=int, required=True); ap.add_argument('--direction', choices=['min', 'max'], default='max')
    ap.add_argument('--embed', default='http://127.0.0.1:18797'); ap.add_argument('--gw-proxy-port', type=int, default=0)
    ap.add_argument('--tool-deny-regex', default='')   # the launcher passes the task's pattern (a public-area write matching it is refused)
    ap.add_argument('--set', action='append', default=[], help='key=value (JSON): override one of core.C')
    return ap.parse_known_args(argv)[0]   # the launcher's other netd arguments mean nothing here
def start(a):   # set everything up (also used by the tests in-process)
    core.init(a, a.set); gateway.init(a.home); embed.init(a.embed)
    for m in MODULES: m.init()
    core.every(core.C['tick_s'], background, 'background')


_last = {'snap': 0.0, 'pickle': 0.0}
def background():
    now = core.now(); sg = gateway.subgoals() if gateway.GW else []
    with core.LOCK:
        if sg: deal.track(sg, now); board.tick(now, sg); board.lease_tick(now, sg); effort.tick(now, sg); deal.staff_event(sg, now); deal.stop_rule(sg, now)
        semantic.maybe_recluster(now); S = core.S
        if now - _last['snap'] > 120:
            _last['snap'] = now
            core.log('snapshot', overhead=dict(embed.OVH), clusters=S['clusters'], facts=S['facts'],
                     agents={i: {'doing': x['doing'][:200], 'released': x.get('released'), 'sleeping': x.get('sleeping'), 'asleep_t': x.get('asleep_t'),
                                 'p': base64.b64encode(p.astype(np.float16).tobytes()).decode() if (p := semantic.pos(x)) is not None else None} for i, x in S['agents'].items()},
                     asks={m['id']: {'status': m['status'], 'taker': m.get('taker'), 'sub': m['sub'], 'v': round(board.value(m, sg), 4), 'tier': m.get('tier')} for m in board.live_asks()},
                     files={k: len(v) for k, v in S['files'].items()})
        if now - _last['pickle'] > 30: _last['pickle'] = now; core.save_state()
def main():
    a = args(); start(a); gateway.serve_proxy(a.gw_proxy_port)   # the pass-through is up before the startup line a launcher may wait for
    print(f"netd {a.name} config=netr direction={a.direction} gw-proxy=127.0.0.1:{a.gw_proxy_port if gateway.GW else None} on 127.0.0.1:{a.port}", flush=True)
    core.serve(a.port)


if __name__ == '__main__': main()
