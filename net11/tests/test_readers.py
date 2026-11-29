"""readers: verify claims (cases folder; the writer masked), the reader cap, one claimant per role, cases delivered -> the interface's check ->
live (the writer told) / rejected; a case set refuted -> re-checked; probe --done posts on the item (the writer told); propose (--use /
--decline by the writer only; a proposer comes first in the queue); reader claims expire; a role closed until the item progresses."""
import json, os, time, unittest
from harness import Harness
from net11 import core, readers, leases, info

def wait(fn, t=10):
    t0 = time.time()
    while time.time() - t0 < t:
        if fn(): return True
        time.sleep(0.05)
    return False

class T(unittest.TestCase):
    def setUp(self):
        self.h = Harness({'deal': False}); [self.h.gate(a) for a in ('w', 'r1', 'r2', 'r3')]; self.h.net('w', 'take', sub='t1')
    def tearDown(self): self.h.close()
    def test_roles_cap(self):
        self.assertTrue(self.h.net('r1', 'verify', sub='t1').startswith('ok: you verify t1'))
        self.assertIn('r1 verifys t1 now', self.h.net('r2', 'verify', sub='t1'))
        self.assertTrue(self.h.net('r2', 'probe', sub='t1').startswith('ok: you probe t1'))
        self.assertIn('as many readers as it takes', self.h.net('r3', 'propose', sub='t1'))
        self.assertIn('r1', json.load(open(f'{self.h.home}/kb/net/blind/w.json')).get('authors', []))
        self.assertIn('you write t1', self.h.net('w', 'probe', sub='t1'))
    def test_cases_live_and_rejected(self):
        self.h.net('r1', 'verify', sub='t1'); fold = readers.case_folder('r1', 't1'); open(f'{fold}/c.json', 'w').write('{}')
        self.h.gw.case_ok = False; self.assertTrue(self.h.net('r1', 'verify', sub='t1', done='edge sizes').startswith('ok: case set c1'))
        self.assertTrue(wait(lambda: any(e['op'] == 'failed' for e in self.h.events('cases')))); self.assertIn('CASES REJECTED', self.h.net('r1', 'view'))
        self.h.gw.case_ok = True; self.assertTrue(self.h.net('r1', 'verify', sub='t1', done='edge sizes').startswith('ok: case set c2'))
        self.assertTrue(wait(lambda: any(e['op'] == 'live' for e in self.h.events('cases'))))
        self.assertIn('VALIDATION CASES on t1', self.h.net('w', 'view')); self.assertTrue(os.listdir(f'{self.h.home}/kb/net/cases/t1'))
        self.assertIn('done since its last progress', self.h.net('r2', 'verify', sub='t1'))
        out = self.h.net('r3', 'post', type='finding', text='case c1 is outside the input range', refutes='t1:c2')
        self.assertIn('goes back to the task interface', out); self.assertTrue(wait(lambda: any(e['op'] == 'recheck_ok' for e in self.h.events('cases'))))
    def test_probe_propose(self):
        self.h.net('r1', 'probe', sub='t1'); out = self.h.net('r1', 'probe', sub='t1', done='80 % in the edge loop')
        self.assertIn('Probe of t1 delivered: its writer w is told', out); self.assertIn('PROBE on t1 by r1', self.h.net('w', 'view'))
        os.makedirs(f'{self.h.home}/open/shared/t1', exist_ok=True); open(f'{self.h.home}/open/shared/t1/v.py', 'w').write('x')
        self.assertIn('proposal #1 for t1 recorded', self.h.net('r2', 'propose', sub='t1', pub=['/run/coral/open/shared/t1/v.py'], text='blocked loop'))
        self.h.net('r3', 'queue', item='t1'); self.h.net('r2', 'queue', item='t1'); self.assertEqual(leases.q_order('t1')[0]['agent'], 'r2')
        self.assertIn('only the writer', self.h.net('r3', 'propose', sub='t1', use='1')); self.assertIn('used', self.h.net('w', 'propose', sub='t1', use='1'))
    def test_expire_and_reopen(self):
        self.h.net('r1', 'probe', sub='t1'); self.h.tick(1300); readers.tick(core.now()); self.assertEqual(readers.live('t1'), [])
        self.h.net('r1', 'probe', sub='t1'); self.h.net('r1', 'probe', sub='t1', done='measured'); self.assertNotIn('probe', readers.open_roles('t1', self.h.gw.summary('t1'), core.now()))
        self.h.tick(1); self.h.net('w', 'take', sub='t1'); self.h.tool('w', {'cmd': 'submit', 'game': 't1', 'code': '# SPEED=3'})
        self.assertIn('probe', readers.open_roles('t1', self.h.gw.summary('t1'), core.now()))

if __name__ == '__main__': unittest.main()
