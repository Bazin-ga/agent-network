"""net12 (research/agent-net-2026-11-13/net12-spec.md): the counted effort (tenures, the 120 s floor and merge, E / own, untried, p, adaptive T),
the item value v = share x value x p, the DUE lease (EARLY / LATE, the LEASE DUE line, every write refused by the pass-through without an upstream
call, the grace from the first show (refusal / view / news), keep clears it (renew_keep, renew_outcome), release clears it with an untried offer,
the grace expiry moves the writer, the moved refusal), stall by effort (< 2 min stints, merging, >= 2 writers with >= 5 min each,
the retry slot), the queue handover (only with a queue), the opening plan (planners, dealt others, proposals, synthesis, PLAN line, `net plan`,
`net plan update`, masks; the gate holding agents when items < agents, parts as asks with shares and the needs boost; spreading), the
configuration (net12 = net11g + five keys; every other configuration keeps the defaults) and the CLI (`net keep` / `net plan` only where the
netd names them; elsewhere the old bytes)."""
import http.server, json, os, subprocess, sys, threading, unittest
from harness import Harness
from net11 import alloc, config, core, effort, gateway as gwy, leases, netd11, plan, renew, staffing
CLI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bin', 'net11')
NEW = {'alloc': 'marginal', 'renew': True, 'stall': 'effort', 'handover': 'queue', 'plan': True}


def step(h, s, acts=()):   # advance the fake clock; the agents' actions; then the netd's loops once (no threads in the unit tests)
    h.tick(s)
    for ag, k in acts: h.tool(ag, {'cmd': 'act', 'game': k, 'action': 1})
    netd11.background()
    with core.LOCK: effort.tick(core.now())
    if core.on('renew'):
        with core.LOCK: renew.tick(core.now(), gwy.subgoals())
    leases.loop()
def mine(ag): return leases.sub_of(ag, gwy.subgoals(), core.now())
def ev(h, name, **kw): return [e for e in h.events(name) if all(e.get(k) == v for k, v in kw.items())]
def P(*blocks): return json.dumps({'blocks': [dict(title=t, deliverables=d, share=s, **({'needs': n} if n else {})) for t, d, s, n in blocks]})


class Config(unittest.TestCase):
    def test_net12_and_defaults(self):
        g, n = config.build('net11g'), config.build('net12')
        self.assertEqual({k for k in g if g[k] != n[k]}, set(NEW) | {'name', 'ctx_new_item'}); self.assertEqual({k: n[k] for k in NEW}, NEW)   # + ctx_new_item (ctxrot-prep: test_ctxmark.py)
        for name in config.CONFIGS:
            if name == 'net12': continue
            c = config.build(name); self.assertEqual((c['alloc'], c['renew'], c['stall'], c['handover'], c['plan']), ('flat', False, 'count', 'none', False), name)
        b = config.BASE
        self.assertEqual((b['renew_t_s'], b['renew_t_min_s'], b['renew_t_max_s'], b['renew_grace_s'], b['stall_effort_s'], b['stall_writer_min_s'], b['stint_min_s'],
                          b['queue_handover_s']), (720, 480, 1800, 180, 1800, 300, 120, 1200))
        self.assertEqual(config.build('net12', ['renew_t_s=240'])['renew_t_s'], 240); self.assertEqual(config.build('net11', ['stall=effort'])['stall'], 'effort')
        with self.assertRaises(SystemExit): config.build('net11', ['alloc=other'])
        with self.assertRaises(SystemExit): config.build('net12', ['islands=true'])   # plan = islands' opening without membership: not both


class Effort(unittest.TestCase):
    def setUp(self): self.h = Harness({'plan': False}, mode='pilot', tasks=('t1', 't2', 't3'), count=3, name='net12')
    def tearDown(self): self.h.close()
    def test_tenures_floor_merge_E_own_untried(self):
        with core.LOCK:
            t0 = core.now(); r = effort.rec('t1')
            effort.on_pilot('t1', None, 'a', t0)
            self.assertEqual(effort.E('t1', t0 + 60), 0.0); self.assertTrue(effort.untried('t1', t0 + 60))       # < 120 s: not counted yet
            self.assertEqual(effort.E('t1', t0 + 180), 180.0); self.assertFalse(effort.untried('t1', t0 + 180))
            effort.on_pilot('t1', 'a', None, t0 + 200); effort.on_pilot('t1', None, 'a', t0 + 260)               # back within 120 s: one tenure
            self.assertEqual(len(r['ten']), 1); self.assertIsNone(r['ten'][0]['end'])
            effort.on_pilot('t1', 'a', None, t0 + 400); effort.on_pilot('t1', None, 'b', t0 + 450)               # another writer: a's tenure is final
            self.assertTrue(r['ten'][0]['final']); self.assertEqual(len(r['ten']), 2)
            effort.on_pilot('t1', 'b', None, t0 + 500)                                                            # b: 50 s, not counted
            effort.tick(t0 + 700); self.assertTrue(r['ten'][1]['final'])
            self.assertEqual(effort.E('t1', t0 + 700), 400.0); self.assertEqual(effort.own('t1', 'a', t0 + 700), 400.0); self.assertEqual(effort.own('t1', 'b', t0 + 700), 0.0)
            effort.on_pilot('t1', None, 'a', t0 + 800); effort.on_progress('t1', t0 + 900)                       # progress resets: only after it counts
            self.assertEqual(effort.E('t1', t0 + 1000), 100.0); self.assertEqual(effort.EF()['samples'], [400.0])   # the sample: a's own counted effort since the last progress (its open 100 s: not yet counted)
    def test_p_value_and_adaptive_T(self):
        with core.LOCK:
            t0 = core.now(); effort.on_pilot('t2', None, 'a', t0 - 1440)
            self.assertEqual(effort.T_s(), 720.0); self.assertAlmostEqual(effort.p('t2', t0), 0.5); self.assertEqual(effort.p('t1', t0), 1.0)
            self.assertAlmostEqual(effort.p('t2', t0 + 10 ** 5), 0.1)                                              # floor
            sg = gwy.subgoals(); its = {k: v for v, kind, k, o in staffing.items(sg, t0)}
            self.assertAlmostEqual(its['t2'], 0.5); self.assertEqual(its['t1'], 1.0)                              # v = 1 x value x p
            self.assertEqual(alloc.why('sub', 't1', None, t0), 'untried'); self.assertIn('p 0.50: 24 writer-min', alloc.why('sub', 't2', None, t0))
            self.assertIn('v=0.50 (p 0.50: 24 writer-min since its last progress)', leases.sub_row(gwy.sub_get('t2', sg), t0, 'x'))
            effort.EF()['samples'][:] = [100.0] * 11; self.assertEqual(effort.T_s(), 720.0); self.assertFalse(effort.adaptive())
            effort.EF()['samples'].append(5000.0); self.assertEqual(effort.T_s(), 480.0)                           # p75 = 100 -> clamped to 480
            effort.EF()['samples'][:] = [3000.0] * 12; self.assertEqual(effort.T_s(), 1800.0)
            effort.EF()['samples'][:] = [600.0] * 9 + [900.0] * 3; self.assertEqual(effort.T_s(), 675.0)

    def test_progress_marks_tried(self):   # net12-al-prep: progress without a counted tenure (AlgoTune: claimed, delivered, accepted, released < 2 min)
        with core.LOCK:
            t0 = core.now(); effort.on_pilot('t3', None, 'a', t0); effort.on_progress('t3', t0 + 50); effort.on_pilot('t3', 'a', None, t0 + 60)
            effort.tick(t0 + 300)
            self.assertFalse(effort.untried('t3', t0 + 300)); self.assertEqual(effort.E('t3', t0 + 300), 0.0)      # tried; no counted effort
            self.assertEqual(effort.EF()['samples'], []); self.assertTrue(effort.untried('t2', t0 + 300))          # no T sample (< 120 s); others untouched


class Stall(unittest.TestCase):
    def setUp(self): self.h = Harness({'plan': False}, mode='pilot', tasks=('t1', 't2'), count=3, name='net12')
    def tearDown(self): self.h.close()
    def run_(self, spans, end_t):   # spans: [(agent, start min, end min)] -> the item's record after the merge window
        with core.LOCK:
            t0 = core.now()
            for ag, a, b in spans: effort.on_pilot('t1', None, ag, t0 + 60 * a); effort.on_pilot('t1', ag, None, t0 + 60 * b)
            effort.tick(t0 + 60 * end_t); return effort.rec('t1'), t0
    def test_two_writers_fire(self):
        r, t0 = self.run_([('a', 0, 25), ('b', 26, 32)], 40)
        self.assertTrue(r['stall']); self.assertAlmostEqual(r['le'], t0 + 32 * 60); self.assertTrue(staffing.stalled('t1'))
        e = ev(self.h, 'stall', op='fire')[0]; self.assertEqual(e['W'], 31.0); self.assertEqual(sorted(e['counted']), ['a', 'b'])
        with core.LOCK:
            sg = gwy.subgoals(); self.assertNotIn('t1', [g['item'] for g in staffing.demand(sg, t0 + 40 * 60)])   # out of the work worth doing ...
            self.assertFalse(staffing.retry_open('t1', t0 + 61 * 60)); self.assertTrue(staffing.retry_open('t1', t0 + 62 * 60))   # ... until its retry slot
            effort.on_pilot('t1', None, 'c', t0 + 63 * 60); effort.on_pilot('t1', 'c', None, t0 + 70 * 60); effort.tick(t0 + 80 * 60)   # a failed retry
            self.assertEqual(r['rf'], 1); self.assertFalse(staffing.retry_open('t1', t0 + 129 * 60)); self.assertTrue(staffing.retry_open('t1', t0 + 130 * 60))
            effort.on_progress('t1', t0 + 131 * 60); self.assertFalse(r['stall']); self.assertEqual(r['rf'], 0)
    def test_one_writer_or_a_short_look_does_not_fire(self):
        r, _ = self.run_([('a', 0, 40)], 50); self.assertFalse(r['stall'])                                     # one writer
        r, _ = self.run_([('a', 51, 80), ('b', 81, 85)], 95); self.assertFalse(r['stall'])                     # b: 4 min < 5 min (stall_writer_min_s)
        r, _ = self.run_([('b', 96, 97.5)], 100); self.assertFalse(r['stall'])                                 # b again but < 2 min: not counted
        r, _ = self.run_([('b', 101, 103)], 110); self.assertTrue(r['stall'])                                  # now b has 4 + 2 >= 5 min
    def test_merged_retakes_count_once(self):   # vc33: one writer's re-claims within 2 min are one tenure, not several failed stints
        r, t0 = self.run_([('a', 0, 20), ('b', 21, 26), ('b', 27, 28), ('b', 29, 33)], 45)
        self.assertEqual([t['parts'] for t in r['ten']], [1, 3]); self.assertTrue(r['stall']); self.assertEqual(r['rf'], 0)
        self.assertAlmostEqual(r['fired'], t0 + 33 * 60)


class Renew(unittest.TestCase):   # net12-spec 2 / 2b: DUE, the refusal of every write, the grace from the first show, keep / release / move
    S = {'plan': False, 'renew_t_s': 300, 'renew_grace_s': 60}
    def start(self, tasks=('t1', 't2', 't3'), sets=None):
        self.h = h = Harness(dict(self.S, **(sets or {})), mode='pilot', tasks=tasks, count=3, name='net12')
        self.assertTrue(h.gate('a1')); netd11.background(); self.k = mine('a1'); self.assertTrue(self.k); return h
    def tearDown(self): self.h.close()
    def to_due(self):
        h, k = self.h, self.k
        for _ in range(4): step(h, 60, [('a1', k)])
        self.assertFalse(ev(h, 'renew_due'))
        step(h, 70, [('a1', k)]); n = ev(h, 'renew_due'); self.assertEqual(len(n), 1); return n[0]
    def test_refusal_on_every_write_until_keep(self):   # no upstream call while DUE; keep clears it at once
        h = self.start(); k = self.k; n = self.to_due(); n0 = len(h.gw.log)
        self.assertEqual(n['item'], k); self.assertNotEqual(n['offer'], k); self.assertTrue(effort.untried(n['offer']))
        x = h.tool('a1', {'cmd': 'act', 'game': k, 'action': 1})
        self.assertTrue(x['error'].startswith(f'LEASE DUE: {k}: 5 min of your effort without progress while 2 items have not been tried yet. Keep it only if'), x)
        self.assertIn(f'`net keep {k} "<reason>"` (renews for another 5 min); otherwise give it back with a note (`net release {k} "<note>"`) and take NEXT ITEM: {n["offer"]}.', x['error'])
        self.assertIn('NOT sent', x['error']); self.assertEqual(len(h.gw.log), n0)                                     # not forwarded: no action spent
        sh = ev(h, 'renew_shown'); self.assertEqual([(e['via'], e['first']) for e in sh], [('refusal', True)])
        for _ in range(2): self.assertIn('LEASE DUE', h.tool('a1', {'cmd': 'reset', 'game': k})['error'])           # every further write: the same refusal
        self.assertEqual(len(h.gw.log), n0); self.assertEqual(core.S['renew']['rec'][k]['refusals'], 3)
        self.assertIn('at least 20 characters', h.net('a1', 'keep', item=k, why='short'))
        self.assertIn('you do not write', h.net('a2', 'keep', item=k, why='x' * 30))
        out = h.net('a1', 'keep', item=k, why='the frames show the exit; two more moves will finish the level')
        self.assertTrue(out.startswith(f'ok: you keep {k}'), out)
        kp = ev(h, 'renew_keep')[0]; self.assertEqual((kp['untried'], kp['due'], kp['refusals']), (2, True, 3)); self.assertIn('two more moves', kp['reason'])
        self.assertEqual(h.tool('a1', {'cmd': 'act', 'game': k, 'action': 1}), {'ok': True}); self.assertEqual(len(h.gw.log), n0 + 1)   # cleared: forwarded
        self.assertNotIn('LEASE DUE', h.net('a1', 'view'))
    def test_grace_from_first_show_then_move(self):
        h = self.start(); k = self.k; n = self.to_due()
        for _ in range(4): step(h, 60)                                                                                 # 4 min, never shown: no move
        self.assertFalse(ev(h, 'renew_move')); self.assertFalse(ev(h, 'renew_shown'))
        v = h.net('a1', 'view'); line = [l for l in v.split('\n') if l.startswith('LEASE DUE')]
        self.assertEqual(len(line), 1, v); self.assertTrue(line[0].endswith('[1 min left]')); self.assertEqual(ev(h, 'renew_shown')[0]['via'], 'view')
        self.assertEqual(sum(1 for l in v.split('\n') if 'LEASE DUE' in l), 1)                                         # once (its news line is taken out)
        step(h, 30); self.assertFalse(ev(h, 'renew_move'))
        step(h, 35); mv = ev(h, 'renew_move'); self.assertEqual(len(mv), 1); self.assertEqual(mv[0]['via'], ['view'])
        self.assertTrue(ev(h, 'lease_end', item=k, how='moved')); self.assertEqual(mv[0]['to'], n['offer'])
        self.assertEqual(mine('a1'), n['offer']); self.assertTrue(ev(h, 'lease_take', agent='a1', item=n['offer'], via='moved'))
        self.assertTrue(h.gw.g[k]['handoff_note'].startswith('moved: no progress in'))
        v = h.net('a1', 'view'); self.assertIn(f'MOVED: {k} → {n["offer"]}', v); self.assertIn(f'STARTING POINT: you write {n["offer"]} (taken for you when the network moved you', v)
        x = h.tool('a1', {'cmd': 'act', 'game': k, 'action': 1}); self.assertTrue(x['error'].startswith(f'MOVED: the network gave {k} back for you'), x)
        self.assertTrue(ev(h, 'renew_moved_refusal'))
    def test_news_shows_it_too(self):   # a `net` reply carries the line (news); the grace starts there
        h = self.start(); k = self.k; self.to_due()
        r = h.net('a1', 'doing', doing=f'{k}: testing the exit'); self.assertIn('LEASE DUE', r)
        step(h, 5); self.assertEqual(ev(h, 'renew_shown')[0]['via'], 'news')
        step(h, 60); self.assertTrue(ev(h, 'renew_move'))
    def test_keep_outcome(self):   # renew_outcome: progressed within the next T, or not
        h = self.start(); k = self.k; self.to_due()
        h.net('a1', 'keep', item=k, why='the frames show the exit; two more moves will finish the level')
        step(h, 60, [('a1', k)]); h.gw.g[k]['levels'] += 1; step(h, 10, [('a1', k)])
        oc = ev(h, 'renew_outcome'); self.assertEqual(len(oc), 1); self.assertTrue(oc[0]['progressed']); self.assertEqual(oc[0]['how'], 'progress')
        for _ in range(5): step(h, 60, [('a1', k)])
        self.assertEqual(len(ev(h, 'renew_due')), 2)                                                                   # progress reset the count: DUE again after T
        h.net('a1', 'keep', item=k, why='mapped the switch; trying the left door next with the key')
        for _ in range(5): step(h, 60, [('a1', k)])
        oc = ev(h, 'renew_outcome'); self.assertEqual(len(oc), 2); self.assertFalse(oc[1]['progressed']); self.assertEqual(oc[1]['how'], 'no progress within T')
    def test_release_clears_and_offers_an_untried_item(self):
        h = self.start(); k = self.k; n = self.to_due(); h.tool('a1', {'cmd': 'act', 'game': k, 'action': 1})
        out = h.net('a1', 'release', sub=k, note='tried the left door; try the switch')
        self.assertIn(f"NEXT ITEM: {n['offer']} is free (v=1.00, untried;", out); self.assertNotIn(f'NEXT ITEM: {k} ', out)
        step(h, 5); rl = ev(h, 'renew_release'); self.assertTrue(rl and rl[0]['refusals'] == 1)
    def test_late_no_due(self):   # every other item has been tried: no DUE
        h = self.start(tasks=('t1', 't2'))
        o = 't2' if self.k == 't1' else 't1'
        with core.LOCK: effort.on_pilot(o, None, 'zz', core.now() - 600); effort.on_pilot(o, 'zz', None, core.now() - 300)
        for _ in range(8): step(h, 60, [('a1', self.k)])
        self.assertFalse(ev(h, 'renew_due')); self.assertEqual(h.tool('a1', {'cmd': 'act', 'game': self.k, 'action': 1}), {'ok': True})
        with core.LOCK: self.assertEqual(renew.phase(gwy.subgoals(), core.now()), 'late')
    def test_staff_event_fields(self):
        h = self.start(); self.to_due(); step(h, 60, [('a1', self.k)])
        st = h.events('staff')[-1]; self.assertIn('effort', st); self.assertIn('renew', st)
        self.assertEqual(st['effort']['T_s'], 300.0); self.assertEqual(st['renew']['phase'], 'early'); self.assertEqual(st['renew']['due'], [self.k])
        self.assertIn(self.k, st['effort']['W_min']); self.assertIn('work', st)


class QueueHandover(unittest.TestCase):
    def test_only_with_a_queue(self):
        h = Harness({'plan': False, 'renew': False, 'queue_handover_s': 600}, mode='pilot', tasks=('t1', 't2'), count=3, name='net12')
        try:
            self.assertTrue(h.gate('a1')); self.assertTrue(h.gate('a2')); netd11.background(); k = mine('a1'); k2 = mine('a2')
            for _ in range(11): step(h, 60, [('a1', k), ('a2', k2)])
            self.assertEqual(mine('a1'), k); self.assertFalse(ev(h, 'queue_handover'))                            # 11 min, nobody queued: kept
            self.assertTrue(h.net('a2', 'release', sub=k2, note='n').startswith('ok')); self.assertTrue(h.net('a2', 'queue', item=k).startswith('ok: you are #1'))
            step(h, 5, [('a1', k)]); step(h, 5)
            self.assertTrue(ev(h, 'queue_handover', item=k, to='a2')); self.assertTrue(ev(h, 'lease_end', item=k, how='queue'))
            self.assertTrue(ev(h, 'handover', item=k, agent='a2')); self.assertEqual(mine('a2'), k)
            self.assertIn(f'YOUR LEASE ON {k} PASSED TO a2', h.net('a1', 'view')); self.assertIn('HANDOVER', h.net('a2', 'view'))
        finally: h.close()


class Plan(unittest.TestCase):
    def test_open_mode(self):   # dealable items >= the agents the gate releases: planners plan, the others start at once
        h = Harness({'renew': False}, mode='pilot', tasks=('t1', 't2', 't3', 't4', 't5', 't6'), count=6, name='net12')
        try:
            self.assertEqual([h.gate(a) for a in ('a1', 'a2', 'a3', 'a4')], [True] * 4)
            self.assertEqual(core.S['plan']['mode'], 'open'); self.assertEqual(core.S['plan']['planners'], ['a1', 'a2', 'a3'])
            self.assertIsNone(mine('a1')); self.assertTrue(mine('a4'))                                            # planners: no starting point
            v1 = h.net('a1', 'view'); self.assertIn('PLAN — you are one of the 3 agents who plan this task', v1); self.assertIn('SUB-AGENT', v1)
            self.assertFalse([l for l in v1.split('\n') if l.startswith(('STARTING POINT', 'NEXT ITEM', 'READER WORK'))], v1)   # no offer while planning
            self.assertTrue([l for l in h.net('a4', 'view').split('\n') if l.startswith('STARTING POINT')])
            self.assertEqual(plan.planner_masks(core.now(), [])['a1'], {'a2', 'a3'})
            with core.LOCK: self.assertIn('a1', staffing.staff(gwy.subgoals(), core.now())['busy'])            # planners are not asked to sleep
            A = P(('click games', ['t1', 't2', 't3'], 0.6, ['keyboard games']), ('keyboard games', ['t4', 't5', 't6'], 0.4, None))
            o = h.net('a1', 'plan', op='propose', plan=A); self.assertIn('Proposals in: 1 of 3', o); self.assertIn('The network dealt you', o); self.assertTrue(mine('a1'))
            self.assertIn('error: only the planners', h.net('a4', 'plan', op='propose', plan=A))
            h.net('a2', 'split', item='', plan=A)                                                                 # `net split --file` works too
            o = h.net('a3', 'plan', op='propose', plan=P(('all', ['t1', 't2', 't3', 't4', 't5', 't6'], 1.0, None)))
            self.assertIn('yours was the last', o); self.assertIn('SYNTHESIS', o); self.assertEqual(plan.planning(), {'a3'})
            self.assertIn('error: proposals are closed', h.net('a1', 'plan', op='propose', plan=A))
            o = h.net('a3', 'plan', op='propose', plan=A); self.assertIn('the plan is final: 2 blocks', o); self.assertTrue(mine('a3'))
            B = core.S['plan']['blocks']; self.assertEqual([b['needs'] for b in B], [['B2'], []]); self.assertEqual(core.S['plan']['item_block']['t5'], 'B2')
            k4 = mine('a4'); pl = [l for l in h.net('a4', 'view').split('\n') if l.startswith('PLAN:')]
            self.assertTrue(pl and f'{k4} is in block' in pl[0] and 'its items:' in pl[0], pl)
            s = h.net('a4', 'plan'); self.assertIn('B1 «click games» share 0.60 · needs B2', s); self.assertIn('needed by B1', s)
            with core.LOCK: v0 = {k: v for v, _, k, _ in staffing.items(gwy.subgoals(), core.now())}
            u = h.net('a5', 'plan', op='update', block='B2', share='0.9', needs='', why='the keyboard games teach the controls first')
            self.assertIn('updated: share 0.40 -> 0.90', u); self.assertIn('v does not change', u); self.assertTrue(ev(h, 'plan_update', block='B2'))
            with core.LOCK: self.assertEqual(v0, {k: v for v, _, k, _ in staffing.items(gwy.subgoals(), core.now())})   # task-given items: share 1, no boost
            self.assertIn('at least 10 characters', h.net('a5', 'plan', op='update', block='B1', share='0.5', why='x'))
            self.assertEqual([e['agent'] for e in h.events('plan_deal')], ['a1', 'a2', 'a3'])
        finally: h.close()
    def test_spread_prefers_blocks_with_fewer_writers(self):
        h = Harness({'renew': False}, mode='pilot', tasks=('t1', 't2', 't3', 't4', 't5', 't6'), count=6, name='net12')
        try:
            for a in ('a1', 'a2', 'a3'): h.gate(a)
            A = P(('one', ['t1', 't2', 't3', 't4'], 0.5, None), ('two', ['t5', 't6'], 0.5, None))
            h.net('a1', 'plan', op='propose', plan=A)
            h.tick(500); plan.loop()                                                                              # one proposal after the proposal time: final as it is
            self.assertEqual(core.S['plan']['phase'], 'final'); self.assertEqual(core.S['plan']['via'], 'single')
            with core.LOCK:
                sg = gwy.subgoals(); now = core.now(); w = {plan.block_of('sub', g['item'], g) for g in sg if leases.writer(g, now)}
                pool = staffing.dealable(sg, now, 'zz'); sp = plan.spread(pool, now, sg)
                cnt = {b: sum(1 for g in sg if leases.writer(g, now) and plan.block_of('sub', g['item'], g) == b) for b in ('B1', 'B2')}
                lo = min(cnt.values()); self.assertTrue(sp and all(cnt[plan.block_of(it[1], it[2], it[3])] == lo for it in sp), (cnt, [it[2] for it in sp]))
        finally: h.close()
    def test_hold_mode_parts_as_asks_with_needs_boost(self):   # one big goal: the others wait; the plan's parts become asks
        h = Harness({'renew': False}, mode='pilot', tasks=('big',), count=5, name='net12')
        try:
            self.assertEqual([h.gate(a) for a in ('a1', 'a2', 'a3', 'a4')], [True, True, True, False])
            self.assertEqual(core.S['plan']['mode'], 'hold'); self.assertEqual(core.S['plan']['kind'], 'parts'); self.assertTrue(ev(h, 'gate_held', agent='a4', why='plan'))
            self.assertIn('one big goal (sub-goal big)', h.net('a1', 'view'))
            A = P(('the parser', ['tokenizer', 'grammar'], 0.5, None), ('the evaluator', ['interpreter'], 0.5, ['the parser']))
            for a in ('a1', 'a2'): h.net(a, 'plan', op='propose', plan=A)
            h.net('a3', 'plan', op='propose', plan=A); o = h.net('a3', 'plan', op='propose', plan=A); self.assertIn('the plan is final: 2 blocks', o)
            ids = ev(h, 'plan_parts')[0]['asks']; self.assertEqual(len(ids), 3)
            m = [core.S['mems'][i - 1] for i in ids]
            self.assertEqual([round(x['share'], 3) for x in m], [0.25, 0.25, 0.5]); self.assertEqual([x['plan_block'] for x in m], ['B1', 'B1', 'B2'])
            self.assertEqual(alloc.share('ask', m[0]['id'], m[0]), 1.5); self.assertEqual(alloc.share('ask', m[2]['id'], m[2]), 1.0)   # B2 needs B1
            self.assertTrue(h.gate('a4'))                                                                         # the plan is final: the usual gate (free asks)
            self.assertIn('#1 tokenizer', h.net('a4', 'plan'))
        finally: h.close()


class Help(unittest.TestCase):
    def test_netd_help_and_cli(self):
        h = Harness({}, mode='pilot', tasks=('t1',), count=2, name='net12')
        try:
            r = h.net('a1', 'help'); self.assertTrue(r.startswith('<<top>>')); self.assertIn('net keep <item> "<reason>"', r); self.assertIn('net plan update <block>', r)
        finally: h.close()
        def cli(args, replies):   # the CLI against a fake netd answering replies[cmd]
            env = {'PATH': '/usr/bin:/bin'}; got = []
            class Hd(http.server.BaseHTTPRequestHandler):
                def log_message(self, *a): pass
                def do_POST(self):
                    d = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0))); got.append(d)
                    b = json.dumps({'text': replies.get(d['cmd'], f"error: unknown command {d['cmd']}")}).encode()
                    self.send_response(200); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
            srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Hd); threading.Thread(target=srv.serve_forever, daemon=True).start()
            env.update(NET_URL=f'http://127.0.0.1:{srv.server_address[1]}', NET_AGENT='a1', NET_TOKEN='t')
            try: p = subprocess.run([sys.executable, '-I', CLI] + args, capture_output=True, text=True, env=env, timeout=30); return p.returncode, p.stdout, got
            finally: srv.shutdown()
        rc, out, got = cli(['keep', 't1', 'the frames show the exit now'], {'help': ''})     # a netd without net12: the old CLI ("unknown command")
        self.assertEqual(rc, 2); self.assertTrue(out.startswith("unknown command 'keep'\nnet commands")); self.assertEqual([g['cmd'] for g in got], ['help'])
        rc, out, got = cli(['keep', 't1', 'the frames show the exit now'], {'help': plan.HELP, 'keep': 'ok: kept'})
        self.assertEqual((rc, out), (0, 'ok: kept\n')); self.assertEqual(got[-1], {'cmd': 'keep', 'args': {'item': 't1', 'why': 'the frames show the exit now'}})
        rc, out, got = cli(['plan', 'update', 'B2', '--share', '0.4', '--needs', 'B1,B3', 'it', 'depends'], {'help': plan.HELP, 'plan': 'ok'})
        self.assertEqual(got[-1]['args'], {'op': 'update', 'block': 'B2', 'share': '0.4', 'needs': 'B1,B3', 'why': 'it depends'})
        rc, out, got = cli(['plan'], {'help': plan.HELP, 'plan': 'PLAN (final'}); self.assertEqual(got[-1]['args'], {'op': 'show'})


if __name__ == '__main__': unittest.main()
