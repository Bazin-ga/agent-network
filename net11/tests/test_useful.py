"""staffing, useful='tight' (option A, a-spec.md): every term of the tight count — (a) free items never attempted, (b) free items with an
accepted improvement in the last useful_hot_s (an accepted delivery, a level gain; on an ask, a proposal its taker used), (c) free sub-goals
whose stall retry slot is open, (d) live writers (sub-goals and taken asks), (e) live reader claims, (f) one open reader slot per written
item whose writer asked for help (an ask of its own on it, a part of its split) — asks counted as items; the gate, DORMANCY SUGGESTED and
waking by the tight count; its texts and 'staff' / 'wake' fields; the config key; and the default (useful='all'): net10w's count, no new
fields, the old texts, and byte-identical replies and events against the net11 installed before this change (equiv_scenario.py)."""
import json, os, subprocess, sys, unittest
from harness import Harness
from net11 import core, config, staffing, gateway as gwy, leases, readers

HERE = os.path.dirname(os.path.abspath(__file__))
ORIG = os.environ.get('NET11_ORIG_ROOT', '/data/agent-net/work/m0-prep/stage2')   # a directory holding the net11 package as installed before
# (since m0-prep, 2026-11-18: the package before useful='work', with m0-prep's ARC fixes; a-prep's reference, work/a-prep/orig-pkg, differs
# from it only by those documented fixes: m0-prep.md section 3)


def st(h):
    with core.LOCK: return staffing.staff(gwy.subgoals(), core.now())
def terms(h):
    t = st(h)['tight']; return (t['untried'], t['hot'], t['retry'], t['writers'], t['readers'], t['help'])


class Tight(unittest.TestCase):
    def mk(self, tasks=('t1', 't2', 't3'), count=6, **kw):
        h = Harness(dict({'deal': False, 'useful': 'tight'}, **kw), tasks=tasks, count=count); self.addCleanup(h.close); return h

    def test_a_untried(self):
        h = self.mk(); h.gate('a1')
        self.assertEqual(terms(h), (3, 0, 0, 0, 0, 0)); self.assertEqual(st(h)['useful'], 3); self.assertEqual(st(h)['tight']['all'], 3)
        h.net('a1', 'take', sub='t1'); h.tick(1); h.net('a1', 'release', sub='t1', note='nothing found'); h.tick(1)
        self.assertTrue(staffing.attempted('t1')); self.assertFalse(staffing.attempted('t2'))
        self.assertEqual(terms(h), (2, 0, 0, 0, 0, 0))                 # t1 was written without an improvement: it no longer counts
        self.assertEqual(st(h)['tight']['all'], 3)                       # the old count still does

    def test_b_hot_delivery(self):
        h = self.mk(useful_hot_s=600); h.gate('a1')
        h.net('a1', 'take', sub='t1'); self.assertTrue(h.tool('a1', {'cmd': 'submit', 'game': 't1', 'code': '# SPEED=2'})['correct'])
        self.assertEqual(terms(h), (2, 0, 0, 1, 0, 0))                 # the writer counts (d); t1 is not free
        h.tick(60); h.net('a1', 'release', sub='t1', note='n'); h.tick(1)
        self.assertEqual(terms(h), (2, 1, 0, 0, 0, 0))                 # free, improved 61 s ago: hot
        h.tick(600 - 62); self.assertEqual(terms(h)[1], 1)
        h.tick(2); self.assertEqual(terms(h), (2, 0, 0, 0, 0, 0))      # older than useful_hot_s: cold

    def test_b_hot_levels(self):   # ARC-like: a level gain seen in the gateway's summaries makes a game hot
        h = self.mk(); now = core.now(); sg = [{'item': 't2', 'progress': 0, 'holder': 'a2', 'state': 'OPEN'}]
        with core.LOCK:
            staffing.track(sg, now); sg[0]['progress'] = 1; sg[0]['holder'] = None; staffing.track(sg, now)
        self.assertTrue(staffing.attempted('t2')); self.assertEqual(staffing.gain_t('t2'), now); self.assertTrue(staffing.hot('t2', now))
        self.assertEqual(terms(h), (2, 1, 0, 0, 0, 0))

    def test_c_retry(self):
        h = self.mk(); now = core.now(); sg = [{'item': 't1', 'progress': 0, 'holder': None, 'state': 'OPEN'}]
        with core.LOCK:
            for i in range(3): sg[0]['holder'] = f'a{i}'; staffing.track(sg, now); sg[0]['holder'] = None; staffing.track(sg, now)
        self.assertTrue(staffing.stalled('t1'))
        self.assertEqual(terms(h), (2, 0, 0, 0, 0, 0))                 # stalled, retry slot closed: not free at all (as before)
        h.tick(staffing.RETRY_S); self.assertEqual(terms(h), (2, 0, 1, 0, 0, 0))   # its retry slot is open: (c)

    def test_d_writers(self):
        h = self.mk(); [h.gate(a) for a in ('a1', 'a2', 'a3')]
        h.net('a1', 'take', sub='t1'); h.net('a2', 'ask', task='write a benchmark', done='a script', sub='t2'); h.net('a3', 'take', id=1)
        self.assertEqual(terms(h), (2, 0, 0, 2, 0, 0))                 # t1 by a1 and ask #1 by a3; a2's ask is not a help request of t2's writer
        self.assertEqual(st(h)['tight']['all'], 2 + 1 + 1 + 2 + 2)       # old: 2 free + 2 writers + 2 reader slots on t1 + 2 on #1

    def test_e_live_readers(self):
        h = self.mk(); [h.gate(a) for a in ('w', 'r1', 'r2')]; h.net('w', 'take', sub='t1')
        self.assertEqual(terms(h), (2, 0, 0, 1, 0, 0)); self.assertEqual(st(h)['tight']['all'], 2 + 1 + 2)   # idle reader slots no longer count
        h.net('r1', 'probe', sub='t1'); h.net('r2', 'verify', sub='t1')
        self.assertEqual(terms(h), (2, 0, 0, 1, 2, 0))
        h.tick(core.C['role_lease_s']); self.assertEqual(terms(h), (2, 0, 0, 1, 0, 0))   # expired claims do not count

    def test_f_help_ask(self):
        h = self.mk(); [h.gate(a) for a in ('w', 'r1', 'x')]; h.net('w', 'take', sub='t1')
        h.net('x', 'ask', task='a kernel for t1', done='kernel', sub='t1')
        self.assertEqual(terms(h)[5], 0)                                 # an ask by somebody else is not the writer asking for help
        h.net('w', 'ask', task='a faster kernel for the inner loop', done='kernel + timing', sub='t1')
        t = st(h)['tight']; self.assertEqual(terms(h), (4, 0, 0, 1, 0, 1)); self.assertEqual(t['help_items'], ['t1'])   # (a): t2, t3, #1, #2
        h.net('r1', 'probe', sub='t1'); self.assertEqual(terms(h), (4, 0, 0, 1, 1, 0))   # the slot is filled by a live reader (no double count)
        h.tick(1); h.net('w', 'release', sub='t1', note='n'); h.tick(1); self.assertEqual(terms(h)[5], 0)   # no writer, no help slot

    def test_f_help_split_and_ask_item(self):
        h = self.mk(); [h.gate(a) for a in ('w', 'p', 'q')]; h.net('w', 'take', sub='t1')
        self.assertIn('t1 is split (#1)', h.net('w', 'split', item='t1', plan='keep 0.4 | the core\n0.3 | the tokenizer | tok()\n0.3 | the tests'))
        self.assertEqual(terms(h), (4, 0, 0, 1, 0, 1))                 # the two parts are untried asks; the writer's split asks for help
        h.net('p', 'take', id=1); self.assertEqual(terms(h), (3, 0, 0, 2, 0, 1))
        self.assertTrue(h.net('p', 'ask', task='a test set for the tokenizer', done='tests', parent='1', share='0.5').startswith('ok: ask #'))
        self.assertEqual(st(h)['tight']['help_items'], ['t1', '#1'])   # the taker of #1 asked for help on it (a child ask)

    def test_asks_attempted_and_used_proposal(self):
        h = self.mk(); [h.gate(a) for a in ('a1', 'a2', 'a3')]
        h.net('a1', 'ask', task='write a benchmark', done='a script', sub='t1'); self.assertEqual(terms(h)[0], 4)
        h.net('a2', 'take', id=1); h.net('a2', 'drop', id=1); self.assertEqual(terms(h)[:2], (3, 0))   # taken once, no improvement: cold
        h.net('a2', 'take', id=1); os.makedirs(f'{h.home}/open/shared/t1', exist_ok=True); open(f'{h.home}/open/shared/t1/b.py', 'w').write('x')
        self.assertIn('proposal #1', h.net('a3', 'propose', sub='#1', pub=['/run/coral/open/shared/t1/b.py'], text='a faster bench'))
        self.assertIn('used', h.net('a2', 'propose', sub='#1', use='1')); h.net('a2', 'drop', id=1)
        self.assertEqual(terms(h)[:2], (3, 1))                           # its taker used a proposal: an accepted improvement of the ask

    def test_gate_dormancy_wake(self):
        h = self.mk(tasks=('t1', 't2'), count=4, useful_hot_s=600)
        self.assertEqual([h.gate(a) for a in ('a1', 'a2', 'a3', 'a4')], [True, True, True, False])   # opening: max(3, 2 untried)
        h.net('a1', 'take', sub='t1'); h.tool('a1', {'cmd': 'submit', 'game': 't1', 'code': '# SPEED=2'})
        h.net('a2', 'take', sub='t2'); h.tick(1); h.net('a2', 'release', sub='t2', note='no idea'); h.tick(1)
        self.assertEqual(terms(h), (0, 0, 0, 1, 0, 0)); self.assertEqual(st(h)['tight']['all'], 1 + 1 + 2)
        v = h.net('a3', 'view')
        self.assertIn('DORMANCY SUGGESTED: 3 agents are online for 1 useful slot(s) (free items never tried or improved in the last 10 min, writers, '
                      'readers, reader slots writers asked for), and you hold nothing.', v)
        self.assertIn('useful slots: 0 free item(s) never tried + 0 improved in the last 10 min + 0 with a retry slot open + 1 writer(s) + 0 reader(s) + '
                      '0 reader slot(s) asked for = 1 (0 sub-goals stalled', v)
        self.assertIn('DORMANCY SUGGESTED', h.net('a2', 'view')); self.assertNotIn('DORMANCY', h.net('a1', 'view'))
        h.net('a2', 'sleep'); h.net('a3', 'sleep'); self.assertFalse(h.gate('a2'))
        h.tick(60); h.net('a1', 'release', sub='t1', note='n'); h.tick(1); h.net('a1', 'sleep')
        self.assertEqual(terms(h), (0, 1, 0, 0, 0, 0))                 # t1 is free and hot: one useful slot, nobody online
        self.assertTrue(h.gate('a2')); self.assertFalse(h.gate('a3'))   # the first sleeper is woken, one only
        w = h.events('wake')[-1]; self.assertEqual((w['agent'], w['useful'], w['tight']['hot'], w['tight']['all']), ('a2', 1, 1, 2))
        h.tick(core.C['staff_s'] + 1)
        with core.LOCK: staffing.staff_event(gwy.subgoals(), core.now())
        s = h.events('staff')[-1]; self.assertEqual((s['useful'], s['tight']['hot'], s['tight']['all']), (1, 1, 2)); self.assertNotIn('hot_min', s['tight'])

    def test_config(self):
        a, b = config.build('net11'), config.build('net11a')
        self.assertEqual((a['useful'], b['useful']), ('all', 'tight')); self.assertEqual({k for k in a if a[k] != b[k]}, {'useful', 'name'})
        self.assertEqual(config.build('net11', ['useful=tight'])['useful'], 'tight'); self.assertEqual(config.build('net11', ['useful="tight"'])['useful'], 'tight')
        self.assertEqual(config.build('net11a', ['useful_hot_s=1200'])['useful_hot_s'], 1200)
        with self.assertRaises(SystemExit): config.build('net11', ['useful=loose'])


class Default(unittest.TestCase):   # useful='all' (net11, net11is): net10w's count, nothing new
    def test_count_fields_texts(self):
        h = Harness({'deal': False}, tasks=('t1', 't2'), count=4); self.addCleanup(h.close)
        [h.gate(a) for a in ('a1', 'a2', 'a3')]; h.net('a1', 'take', sub='t1')
        s = st(h); self.assertNotIn('tight', s); self.assertEqual(s['useful'], 1 + 1 + 2)
        h.net('a2', 'take', sub='t2'); h.tick(1); h.net('a2', 'release', sub='t2', note='n'); h.net('a1', 'release', sub='t1', note='n'); h.net('a1', 'sleep')
        v = h.net('a3', 'view'); self.assertIn('useful slots: 2 free item(s) + 0 writer(s) + 0 reader slot(s) = 2 (', v)
        h.tick(core.C['staff_s'] + 1)
        with core.LOCK: staffing.staff_event(gwy.subgoals(), core.now())
        self.assertNotIn('tight', h.events('staff')[-1])
    def test_dormancy_text(self):
        h = Harness({'readers': False, 'deal': False}, tasks=('t1',), count=4); self.addCleanup(h.close)
        for a in ('a1', 'a2', 'a3'): h.gate(a)
        h.net('a1', 'take', sub='t1')
        self.assertIn('DORMANCY SUGGESTED: 3 agents are online for 1 useful slot(s) (free items, writers, reader work), and you hold nothing.', h.net('a2', 'view'))

    @unittest.skipUnless(os.path.isdir(os.path.join(ORIG, 'net11')), f'no pre-change net11 at {ORIG}')
    def test_byte_identical_to_pre_change(self):   # the same scripted session on the installed net11 before the change and on this one
        py = sys.executable; root_new = os.path.dirname(os.path.dirname(HERE))
        out = {}
        for nm, root in (('orig', ORIG), ('new', root_new)):
            p = subprocess.run([py, '-W', 'ignore', os.path.join(HERE, 'equiv_scenario.py'), root], capture_output=True, text=True, timeout=600)
            self.assertEqual(p.returncode, 0, p.stderr[-2000:]); out[nm] = p.stdout
        a, b = out['orig'].splitlines(), out['new'].splitlines()
        self.assertGreater(len(a), 100)
        diff = [(i, x, y) for i, (x, y) in enumerate(zip(a, b)) if x != y]
        self.assertEqual((len(a), len(b), diff[:3]), (len(b), len(a), []))


if __name__ == '__main__': unittest.main()
