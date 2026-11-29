"""splits: plan errors; the writer's split -> asks with shares (one kept); a proposal by another -> the writer told, rejected with a reason
(a refutable finding) / accepted / in effect after the wait; the network's request when helpers wait and the item does not progress; --no."""
import unittest
from harness import Harness
from net11 import core, splits, info, leases

PLAN = 'keep 0.2 | integrate and deliver\n0.4 | a faster kernel for the inner loop | kernel(x) -> y\n0.3 | a benchmark | bench.py'
class T(unittest.TestCase):
    def setUp(self): self.h = Harness({'deal': False, 'split_idle_s': 60}); [self.h.gate(a) for a in ('w', 'p', 'q')]; self.h.net('w', 'take', sub='t1')
    def tearDown(self): self.h.close()
    def test_plan_errors_and_writer(self):
        self.assertIn('at least two parts', self.h.net('w', 'split', item='t1', plan='0.5 | one'))
        self.assertIn('add up to at most 1', self.h.net('w', 'split', item='t1', plan='0.7 | a\n0.6 | b'))
        out = self.h.net('w', 'split', item='t1', plan=PLAN); self.assertIn('t1 is split (#1): parts #1, #2', out)
        self.assertEqual([info.mem(i)['share'] for i in (1, 2)], [0.4, 0.3]); self.assertEqual(info.mem(1)['split_item'], 't1')
    def test_proposal_reject_refute_timeout(self):
        self.assertIn('goes to its writer w', self.h.net('p', 'split', item='t1', plan=PLAN))
        self.assertIn('SPLIT PROPOSED #1', self.h.net('w', 'view'))
        out = self.h.net('w', 'split', item='t1', reject='1', text='one file, cannot be divided'); self.assertIn('rejected; your reason is posted as #1', out)
        out = self.h.net('q', 'post', type='finding', text='it can: the kernel is separable', refutes='1'); self.assertIn('open again', out)
        self.h.tick(1000); due = splits.tick(core.now(), [])
        self.assertEqual([s['id'] for s in due], [1]); self.assertIn('took effect (timeout)', splits.effect(due[0], 'p', core.now(), 'timeout') + self.h.net('w', 'view'))
    def test_request_and_no(self):
        self.h.net('p', 'queue', item='t1'); self.h.tick(100)
        import net11.gateway as gwy
        splits.tick(core.now(), gwy.subgoals()); self.assertIn('SPLIT REQUESTED: 1 agent(s) are waiting to help on t1', self.h.net('w', 'view'))
        self.assertIn('your answer is posted', self.h.net('w', 'split', item='t1', no='one tiny function'))

if __name__ == '__main__': unittest.main()
