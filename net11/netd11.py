"""netd11 — the run's network server for the net11 ARCHs (svc.sh: `$PYSCI -I net11/netd11.py --home RUN --name --count --port --embed
<netd_args>`). The configuration is the ARCH's (config.py: --config, else kb/arch.txt); `--set key=value` overrides one entry."""
import argparse, base64, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # coral-exp, so that `net11` is a package (-I drops the script dir)
import numpy as np
from net11 import core, config, gateway, embed, info, semantic, asks, files, pub, staffing, leases, readers, splits, reverify, checks, islands, view
from net11 import effort, alloc, plan, renew, ctxmark   # net12 (each idle unless its configuration key is on)

MODULES = (info, semantic, asks, files, pub, staffing, leases, readers, splits, reverify, checks, islands, effort, alloc, plan, renew, ctxmark, view)


def args(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--home', required=True); ap.add_argument('--name', required=True); ap.add_argument('--port', type=int, required=True)
    ap.add_argument('--count', type=int, required=True); ap.add_argument('--direction', choices=['min', 'max'], default='min')
    ap.add_argument('--embed', default='http://127.0.0.1:18797'); ap.add_argument('--half-life-min', type=float, default=40.0)
    ap.add_argument('--tool-deny-regex', default=r'class\s+KernelBuilder|^def\s+play\s*\(')
    ap.add_argument('--check', choices=['off', 'on', 'auto'], default=None); ap.add_argument('--gw-proxy-port', type=int, default=0)
    for o in ('--lease-min', '--check-wait-max-min', '--ask-lease-min', '--ask-expire-min', '--general-min', '--pub-scan-s', '--refresh-s'):
        ap.add_argument(o, type=float, default=None)
    ap.add_argument('--config', default=None, help='the ARCH configuration (config.py); default: the run\'s kb/arch.txt')
    ap.add_argument('--set', action='append', default=[], help='key=value (JSON) overrides of the configuration')
    return ap.parse_args(argv)


def start(a):   # set everything up (also used by the integration tests in-process)
    name = a.config or (open(f'{a.home}/kb/arch.txt').read().strip() if os.path.exists(f'{a.home}/kb/arch.txt') else 'net11')
    core.init(a, config.build(name if name in config.CONFIGS else 'net11', a.set, a))
    gateway.init(a.home); embed.init(a.embed)
    for m in MODULES: m.init()
    gateway.HOOKS[:] = [m.Hook for m, on in ((checks, True), (islands, core.on('islands')), (renew, core.on('renew')), (leases, core.on('leases')), (reverify, core.on('reverify'))) if on]
    core.MODULES[:] = [m.__name__ for m in MODULES]
    core.every(10, background, 'background', first=True)


_last = {'snap': 0.0, 'pickle': 0.0}
def background():
    info.ingest_attempts(); now = core.now()
    sg = gateway.subgoals() if gateway.GW else []
    with core.LOCK:
        if sg:
            staffing.track(sg, now); files.note_pilots(sg); asks.tick(now, sg); files.note_releases(sg); staffing.stop_rule(sg, now)
        semantic.maybe_recluster(now)
        if now - _last['snap'] > 120:
            _last['snap'] = now; S = core.S
            core.log('snapshot', overhead=dict(embed.OVH), clusters=S['clusters'], facts=S['facts'],
                     agents={i: {'best': x['best'], 'evals': x['evals'], 'doing': x['doing'][:200], 'released': x.get('released'), 'sleeping': x.get('sleeping'),
                                 'asleep_t': x.get('asleep_t'), 'p': base64.b64encode(p.astype(np.float16).tobytes()).decode() if (p := semantic.pos(x)) is not None else None}
                             for i, x in S['agents'].items()},
                     asks={m['id']: {'status': m['status'], 'taker': m.get('taker'), 'sub': m['sub'], 'v': round(asks.value(m, sg), 4), 'p': round(asks.priority(m, now, sg), 4)} for m in asks.live_asks()},
                     files={k: len(v) for k, v in S['dossiers'].items()}, strength={m['id']: round(info.strength(m, now), 2) for m in S['mems']},
                     tools={t['id']: {'gets': len(t['gets']), 's': round(info.tool_strength(t, now), 2)} for t in S['tools']})
        if now - _last['pickle'] > 30: _last['pickle'] = now; core.save_state()


def main():
    a = args(); start(a)
    gateway.serve_proxy(a.gw_proxy_port)   # the pass-through is up before the line launch.sh waits for
    C = core.C
    print(f"netd11 {a.name} config={C['name']} " + ' '.join(f"{k}={'on' if C[k] else 'off'}" for k in ('leases', 'readers', 'splits', 'deal', 'reverify', 'islands', 'semantic', 'attempts'))
          + f" check={C['check']} direction={a.direction}"
          + (f" alloc={C['alloc']} renew={'on' if C['renew'] else 'off'} stall={C['stall']} handover={C['handover']} plan={'on' if C['plan'] else 'off'}"
             if (C['alloc'], C['renew'], C['stall'], C['handover'], C['plan']) != ('flat', False, 'count', 'none', False) else '')   # net12's keys (others: as before)
          + (f" ctx_new_item={C['ctx_new_item_tokens']}/{C['ctx_new_item_gap_s']}s" if C['ctx_new_item'] else '')   # net12: a fresh context for a new item (tokens / gap)
          + f" gw-proxy=127.0.0.1:{a.gw_proxy_port if gateway.GW else None} on 127.0.0.1:{a.port}", flush=True)
    core.serve(a.port)


if __name__ == '__main__': main()
