"""staffing, useful='work' (M0, ARCH net11f, the final staffing of version 11; m0-spec.md, m0-prep.md): every term of M0's count -- free
items that are work worth doing (net11's stall rule: a stalled sub-goal counts again when its retry slot opens; attempted and "cold" items
count), free asks above the floor, live writers of sub-goals, takers of asks, live reader claims, one open reader slot per written item whose
writer asked for help (an ask of its own on it, a part of its split; not counted again once a reader holds a claim there); no idle reader
slots, no recent-progress guess. The gate (max(3, M0)), DORMANCY SUGGESTED and waking by M0; its texts and the 'staff' / 'wake' fields;
ARC-like pilots (free games + pilots; WIN and stalled games out); the config key; the identity M0 = free + free_asks + writers + ask_writers
+ readers + help on every 'staff' event of the scripted sessions; the default and tight counts byte-identical to the package before
useful='work'. ArcFixes: the three ARC fixes of m0-prep that apply to every configuration (lapse wording, reader-role wording, no offer-back
in the reply to a release). CheckSlot: the owner's decision of 2026-11-18 (the blind-check slot is a fixed core part, on by itself where
judge attempts are limited, off where they are not)."""
import json, os, subprocess, sys, unittest
from harness import Harness
from net11 import core, config, staffing, gateway as gwy, leases, readers

HERE = os.path.dirname(os.path.abspath(__file__))
REF = os.environ.get('NET11_REF_ROOT', '/data/agent-net/work/m0-prep/stage2')   # the net11 package before useful='work' (with the ARC fixes)


def st(h):
    with core.LOCK: return staffing.staff(gwy.subgoals(), core.now())
def terms(h):
    w = st(h)['work']; return (w['free'], w['free_asks'], w['writers'], w['ask_writers'], w['readers'], w['help'])
def stall(k, n=3):   # n stints on sub-goal k without a level gain (staffing's tracker, as the lease loop sees pilots come and go)
    now = core.now(); sg = [{'item': k, 'progress': 0, 'holder': None, 'state': 'OPEN'}]
    with core.LOCK:
        for i in range(n): sg[0]['holder'] = f'x{i}'; staffing.track(sg, now); sg[0]['holder'] = None; staffing.track(sg, now)


class Work(unittest.TestCase):
    def mk(self, tasks=('t1', 't2', 't3'), count=6, mode='lease', **kw):
        h = Harness(dict({'deal': False, 'useful': 'work'}, **kw), tasks=tasks, count=count, mode=mode); self.addCleanup(h.close); return h

    def test_free_items_count_attempted_or_not(self):
        h = self.mk(); h.gate('a1')
        self.assertEqual(terms(h), (3, 0, 0, 0, 0, 0)); self.assertEqual(st(h)['useful'], 3); self.assertEqual(st(h)['work']['all'], 3)
        h.net('a1', 'take', sub='t1'); h.tick(1); h.net('a1', 'release', sub='t1', note='nothing found'); h.tick(1)
        self.assertTrue(staffing.attempted('t1'))
        self.assertEqual(terms(h), (3, 0, 0, 0, 0, 0))                 # attempted, no gain, "cold": still free work (no recent-progress guess)
        h.tick(3600); self.assertEqual(st(h)['useful'], 3)              # an hour later too

    def test_stalled_out_until_retry_slot(self):
        h = self.mk(); stall('t1'); self.assertTrue(staffing.stalled('t1'))
        self.assertEqual(terms(h)[0], 2)                                 # net11's stall rule: a stalled sub-goal is not work worth doing ...
        h.tick(staffing.RETRY_S); self.assertEqual(terms(h)[0], 3)       # ... until its retry slot opens

    def test_free_asks_above_floor(self):
        h = self.mk(); [h.gate(a) for a in ('a1', 'a2', 'a3')]
        h.net('a1', 'ask', task='write a benchmark for t3', done='a script', sub='t3')
        self.assertEqual(terms(h), (3, 1, 0, 0, 0, 0))                 # an open ask by an agent that writes nothing: a free ask, no help slot
        h.net('a2', 'take', sub='t2'); h.tool('a2', {'cmd': 'submit', 'game': 't2', 'code': '# SPEED=40'}); h.tick(1)   # t2's value: 1/40
        self.assertIn('below the floor', h.net('a3', 'ask', task='a kernel for t2', done='kernel', sub='t2'))
        self.assertEqual(terms(h), (2, 1, 1, 0, 0, 0))                 # its value 0.025 < 0.05: listed, not counted

    def test_writers_and_ask_writers(self):
        h = self.mk(); [h.gate(a) for a in ('a1', 'a2', 'a3')]
        h.net('a1', 'take', sub='t1'); h.net('a2', 'ask', task='write a benchmark', done='a script', sub='t2'); h.net('a3', 'take', id=1)
        self.assertEqual(terms(h), (2, 0, 1, 1, 0, 0)); self.assertEqual(st(h)['useful'], 4)
        self.assertEqual(st(h)['work']['all'], 2 + 1 + 1 + 2 + 2)       # default: 2 free + 2 writers + 2 idle reader slots on t1 + 2 on #1

    def test_live_readers_not_idle_slots(self):
        h = self.mk(); [h.gate(a) for a in ('w', 'r1', 'r2')]; h.net('w', 'take', sub='t1')
        self.assertEqual(terms(h), (2, 0, 1, 0, 0, 0)); self.assertEqual(st(h)['work']['all'], 2 + 1 + 2)   # idle reader slots do not count
        h.net('r1', 'probe', sub='t1'); h.net('r2', 'verify', sub='t1')
        self.assertEqual(terms(h), (2, 0, 1, 0, 2, 0)); self.assertEqual(st(h)['useful'], 5)
        h.tick(core.C['role_lease_s']); self.assertEqual(terms(h), (2, 0, 1, 0, 0, 0))   # expired claims do not count

    def test_help_ask(self):
        h = self.mk(); [h.gate(a) for a in ('w', 'r1', 'x')]; h.net('w', 'take', sub='t1')
        h.net('x', 'ask', task='a kernel for t1', done='kernel', sub='t1')
        self.assertEqual(terms(h), (2, 1, 1, 0, 0, 0))                 # an ask by somebody else is a free ask, not the writer asking for help
        h.net('w', 'ask', task='a faster kernel for the inner loop', done='kernel + timing', sub='t1')
        self.assertEqual(terms(h), (2, 2, 1, 0, 0, 1)); self.assertEqual(st(h)['work']['help_items'], ['t1'])
        h.net('w', 'ask', task='a test set for the inner loop', done='tests', sub='t1')
        self.assertEqual(terms(h)[5], 1)                                 # one slot per item that asked for help, however many asks
        h.net('r1', 'probe', sub='t1'); self.assertEqual(terms(h)[4:], (1, 0))   # filled by a live reader: counted once, as a reader
        h.tick(1); h.net('w', 'release', sub='t1', note='n'); h.tick(1); self.assertEqual(terms(h)[5], 0)   # no writer, no help slot

    def test_help_split_and_child_ask(self):
        h = self.mk(); [h.gate(a) for a in ('w', 'p', 'q')]; h.net('w', 'take', sub='t1')
        self.assertIn('t1 is split (#1)', h.net('w', 'split', item='t1', plan='keep 0.4 | the core\n0.3 | the tokenizer | tok()\n0.3 | the tests'))
        self.assertEqual(terms(h), (2, 2, 1, 0, 0, 1))                 # the two parts are free asks; the writer's split asks for help
        h.net('p', 'take', id=1); self.assertEqual(terms(h), (2, 1, 1, 1, 0, 1))
        self.assertTrue(h.net('p', 'ask', task='a test set for the tokenizer', done='tests', parent='1', share='0.5').startswith('ok: ask #'))
        self.assertEqual(st(h)['work']['help_items'], ['t1', '#1'])     # the taker of #1 asked for help on it (a child ask)

    def test_gate_dormancy_wake(self):
        h = self.mk(tasks=('t1', 't2'), count=5)
        self.assertEqual([h.gate(a) for a in ('a1', 'a2', 'a3', 'a4', 'a5')], [True, True, True, False, False])   # opening: max(3, 2 free)
        h.net('a1', 'take', sub='t1'); h.net('a2', 'take', sub='t2')
        self.assertEqual(terms(h), (0, 0, 2, 0, 0, 0)); self.assertEqual(st(h)['work']['all'], 2 + 2 + 2)
        v = h.net('a3', 'view')
        self.assertIn('DORMANCY SUGGESTED: 3 agents are online for 2 useful slot(s) (free items, writers, readers, reader slots writers asked for), '
                      'and you hold nothing.', v)
        self.assertIn('useful slots: 0 free item(s) + 2 writer(s) + 0 reader(s) + 0 reader slot(s) asked for = 2 (0 sub-goals stalled', v)
        self.assertNotIn('DORMANCY', h.net('a1', 'view'))
        self.assertIn('ok: you are dormant', h.net('a3', 'sleep')); self.assertFalse(h.gate('a3'))
        h.net('a1', 'ask', task='a faster kernel for the inner loop', done='kernel + timing', sub='t1')   # the writer asks for help: +1 free ask, +1 help
        self.assertEqual(st(h)['useful'], 4)
        self.assertTrue(h.gate('a3'))                                    # 4 useful > 2 online: the sleeper is woken
        w = h.events('wake')[-1]; self.assertEqual((w['agent'], w['useful'], w['work']['free_asks'], w['work']['help'], w['work']['all']), ('a3', 4, 1, 1, 2 + 2 + 1 + 2))
        self.assertTrue(h.gate('a4')); self.assertFalse(h.gate('a5'))    # the gate: cap max(3, 4) = 4 online
        h.tick(core.C['staff_s'] + 1)
        with core.LOCK: staffing.staff_event(gwy.subgoals(), core.now())
        s = h.events('staff')[-1]
        self.assertEqual(set(s['work']), {'free', 'free_asks', 'writers', 'ask_writers', 'readers', 'help', 'help_items', 'all'})
        self.assertEqual(s['useful'], s['free'] + s['free_asks'] + s['writers'] + s['ask_writers'] + s['readers'] + s['work']['help'])

    def test_arc_like_pilots(self):   # games: free + pilots; a WIN game and a stalled game (retry slot closed) are out
        h = self.mk(tasks=('g1', 'g2', 'g3', 'g4'), mode='pilot'); h.gate('a1')
        h.net('a1', 'take', sub='g1'); self.assertEqual(terms(h), (3, 0, 1, 0, 0, 0))
        h.gw.g['g3']['state'] = 'WIN'; h.tick(1); self.assertEqual(terms(h), (2, 0, 1, 0, 0, 0))
        stall('g4'); self.assertEqual(terms(h), (1, 0, 1, 0, 0, 0)); self.assertEqual(st(h)['useful'], 2)

    def test_config(self):
        a, b = config.build('net11'), config.build('net11f')
        self.assertEqual((a['useful'], b['useful']), ('all', 'work')); self.assertEqual({k for k in a if a[k] != b[k]}, {'useful', 'name'})
        self.assertEqual(config.build('net11', ['useful=work'])['useful'], 'work'); self.assertEqual(config.build('net11', ['useful="work"'])['useful'], 'work')
        with self.assertRaises(SystemExit): config.build('net11', ['useful=loose'])
        self.assertEqual({c['check'] for c in map(config.build, config.CONFIGS)}, {'auto'})

    def test_identity_on_scripted_sessions(self):   # every 'staff' event of net11f: useful = the fields the event already logs + help
        root = os.path.dirname(os.path.dirname(HERE))
        p = subprocess.run([sys.executable, '-W', 'ignore', os.path.join(HERE, 'equiv_scenario.py'), root, 'useful="work"'], capture_output=True, text=True, timeout=600)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        ev = [json.loads(l)[6] for l in p.stdout.splitlines() if json.loads(l)[3] == 'event']
        staff = [e for e in ev if e['ev'] == 'staff']; self.assertGreater(len(staff), 10)
        for e in staff:
            w = e['work']
            self.assertEqual((w['free'], w['free_asks'], w['writers'], w['ask_writers'], w['readers']), (e['free'], e['free_asks'], e['writers'], e['ask_writers'], e['readers']))
            self.assertEqual(e['useful'], e['free'] + e['free_asks'] + e['writers'] + e['ask_writers'] + e['readers'] + w['help'])
        self.assertTrue(any(e['ev'] == 'sleep_suggested' for e in ev)); self.assertTrue(any(e['ev'] == 'wake' and 'work' in e for e in ev))

    @unittest.skipUnless(os.path.isdir(os.path.join(REF, 'net11')), f'no reference package at {REF}')
    def test_default_and_tight_byte_identical(self):   # adding useful='work' changed nothing for net11 / net11is / net11a
        root = os.path.dirname(os.path.dirname(HERE))
        for c in ('all', 'tight'):
            out = {}
            for nm, r in (('ref', REF), ('new', root)):
                p = subprocess.run([sys.executable, '-W', 'ignore', os.path.join(HERE, 'equiv_scenario.py'), r, f'useful="{c}"'], capture_output=True, text=True, timeout=600)
                self.assertEqual(p.returncode, 0, p.stderr[-2000:]); out[nm] = p.stdout.splitlines()
            self.assertGreater(len(out['ref']), 100); self.assertEqual(out['ref'], out['new'], c)


class ArcFixes(unittest.TestCase):   # every configuration (m0-prep, from arc-n11a-prep 1.4)
    def bg(self, h):
        with core.LOCK: staffing.track(gwy.subgoals(), core.now())
        leases.loop()

    def test_lapse_wording_pilot(self):   # an exclusive pilot (arcgw) idle 15 min: no AlgoTune wording
        h = Harness({'deal': False}, tasks=('g1', 'g2'), mode='pilot'); self.addCleanup(h.close)
        h.gate('a1'); h.net('a1', 'take', sub='g1'); self.bg(h)
        h.tick(core.C['pilot_idle_s'] + 1); self.bg(h); v = h.net('a1', 'view')
        self.assertIn('YOUR LEASE ON g1 ENDED', v); self.assertIn('(no action of yours on it for 15 min)', v); self.assertNotIn('judged deliver', v)

    def test_lapse_wording_lease(self):   # the interface's lease (algogw --lease): unchanged
        h = Harness({'deal': False}, tasks=('t1', 't2')); self.addCleanup(h.close)
        h.gate('a1'); h.net('a1', 'take', sub='t1'); self.bg(h)
        h.tick(core.C['lease_s'] + 1); self.bg(h)
        self.assertIn('(no judged delivery of yours within its lease)', h.net('a1', 'view'))

    def test_done_wording(self):   # a game won while piloted: "is done", not a lapse
        h = Harness({'deal': False}, tasks=('g1', 'g2'), mode='pilot'); self.addCleanup(h.close)
        h.gate('a1'); h.net('a1', 'take', sub='g1'); self.bg(h)
        h.gw.g['g1']['state'] = 'WIN'; h.tick(1); self.bg(h); v = h.net('a1', 'view')
        self.assertRegex(v, r'YOUR LEASE ON g1 ENDED at \d\d:\d\d UTC: g1 is done\.'); self.assertNotIn('no action', v)

    def test_release_no_offer_back(self):   # the reply to a release never offers the item just released (the dealer draws among the others)
        h = Harness({}, tasks=('t1', 't2', 't3'), count=3); self.addCleanup(h.close)
        self.assertTrue(h.gate('a1')); k = leases.sub_of('a1', gwy.subgoals(), core.now()); self.assertTrue(k)
        for i in range(12):
            h.tick(37); r = h.net('a1', 'release', sub=k, note=f'round {i}')
            self.assertIn('ok: you gave', r); self.assertNotIn(f'NEXT ITEM: {k} ', r); self.assertIn('NEXT ITEM: ', r)
            h.tick(1); self.assertTrue(h.net('a1', 'take', sub=k).startswith('ok: you write'))
        self.assertTrue(h.gate('a2')); k2 = leases.sub_of('a2', gwy.subgoals(), core.now())
        h.tick(1); r = h.net('a1', 'release', sub=k, note='last')         # only one other item is free
        other = ({'t1', 't2', 't3'} - {k, k2}).pop(); self.assertIn(f'NEXT ITEM: {other} is free', r)

    def test_reader_role_wording(self):
        h = Harness({'deal': False}, tasks=('t1', 't2')); self.addCleanup(h.close)
        [h.gate(a) for a in ('w', 'r')]; h.net('w', 'take', sub='t1')
        with core.LOCK: rt = readers.roles_text('t1', gwy.sub_get('t1'), 'r', core.now())
        self.assertIn('probe (`net probe t1`: study or measure it, post what you find)', rt); self.assertNotIn('time goes', rt)
        c = h.net('r', 'probe', sub='t1'); self.assertNotIn('checkout', c); self.assertNotIn('time goes', c)
        self.assertIn('what you found', h.net('r', 'probe', sub='t1', done=' '))
        self.assertIn('--done "<what you found>"', h.net('r', 'view'))


class CheckSlot(unittest.TestCase):   # owner's decision 2026-11-18: a fixed core part, on by itself where judge attempts are limited
    def mk(self, attempts):
        h = Harness({'deal': False, 'readers': False}, mode='pilot'); self.addCleanup(h.close); api = h.gw.api
        def limited(ag, d):   # the task interface reports `attempts` judge attempts per step
            r = api(ag, d)
            if d.get('cmd') == 'view' and 'steps' in r: r['steps'] = [dict(s, attempts_left=attempts) for s in r['steps']]
            return r
        h.gw.api = limited
        for a in ('a1', 'a2'): h.gate(a)
        h.net('a1', 'take', sub='t1'); return h

    def test_auto_on_where_limited(self):
        h = self.mk(3); self.assertEqual(core.C['check'], 'auto')
        rep = h.tool('a1', {'cmd': 'submit', 'game': 't1', 'step': 0, 'code': 'def f(): return 1'})
        self.assertTrue(rep.get('queued')); self.assertEqual(core.S['items'][0]['status'], 'pending'); self.assertTrue(h.events('put'))

    def test_auto_off_where_unlimited(self):
        h = self.mk(None)
        rep = h.tool('a1', {'cmd': 'submit', 'game': 't1', 'step': 0, 'code': 'def f(): return 1'})
        self.assertIn('correct', rep); self.assertEqual(core.S['items'], []); self.assertTrue(h.events('submit_forwarded'))


if __name__ == '__main__': unittest.main()
