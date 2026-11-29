"""asks: value conservation (child shares), caps, take / renew / one at a time / drop, resolve closes and notifies, expiry, obsolete
children, refuting an ask with a reason (no --attempt), --dir checked."""
import unittest
from harness import Harness
from net11 import core, asks, info

class T(unittest.TestCase):
    def setUp(self): self.h = Harness({'deal': False}); [self.h.gate(a) for a in ('a1', 'a2', 'a3')]
    def tearDown(self): self.h.close()
    def ask(self, ag='a1', **kw): return self.h.net(ag, 'ask', task='write a benchmark', done='a script', sub='t1', **kw)
    def test_value_children(self):
        self.assertTrue(self.ask().startswith('ok: ask #1'))
        self.assertIn('not possible', self.ask(parent='1', share='1.5'))
        self.assertTrue(self.ask(parent='1', share='0.4').startswith('ok: ask #2')); self.assertAlmostEqual(asks.value(info.mem(2)), 0.4)
        self.assertIn('already have 2 live asks', self.ask())
    def test_take_resolve(self):
        self.ask(); self.assertTrue(self.h.net('a2', 'take', id=1).startswith('ok: you took #1'))
        self.assertIn('renewed', self.h.net('a2', 'take', id=1)); self.assertIn('is taken by a2', self.h.net('a3', 'take', id=1))
        out = self.h.net('a2', 'post', type='finding', text='done: bench.py', resolves='1')
        self.assertIn('resolved ask #1', out); self.assertEqual(info.mem(1)['status'], 'resolved')
    def test_expiry_and_refute(self):
        self.ask(); self.ask(parent='1', share='0.5')
        out = self.h.net('a2', 'post', type='finding', text='not needed: the reference already does it', refutes='1')
        self.assertIn('Ask #1 is refuted and obsolete, with its live children #2', out); self.assertEqual(info.mem(2)['status'], 'obsolete')
        self.ask(ag='a3'); self.h.tick(3700); asks.tick(core.now()); self.assertEqual(info.mem(4)['status'], 'expired')
    def test_dir(self):
        self.assertIn('not a folder of the public area', self.ask(dir='/run/coral/open/shared/t1/nothere'))

if __name__ == '__main__': unittest.main()
