"""reverify: --refutes <sub>@<n> (no --attempt; evidence words), the author does not count, once per agent, 2 refuters trigger the interface's
re-check; passed / rolled back (author, refuters told); the reference @0 cannot be refuted; `net file` lists the versions."""
import time, unittest
from harness import Harness
from net11 import core, reverify

def wait(fn, t=10):
    t0 = time.time()
    while time.time() - t0 < t:
        if fn(): return True
        time.sleep(0.05)
    return False

class T(unittest.TestCase):
    def setUp(self):
        self.h = Harness({'deal': False}); [self.h.gate(a) for a in ('w', 'r1', 'r2')]
        self.h.net('w', 'take', sub='t1'); self.h.tool('w', {'cmd': 'submit', 'game': 't1', 'code': '# SPEED=5'})
    def tearDown(self): self.h.close()
    def test_flow(self):
        self.assertIn('@0 is the reference', self.h.net('r1', 'post', type='finding', text='wrong output on n=0 checked locally', refutes='t1@0'))
        out = self.h.net('w', 'post', type='finding', text='my own version is wrong on n=0', refutes='t1@1'); self.assertIn('does not count', out)
        out = self.h.net('r1', 'post', type='finding', text='returns wrong labels on empty input, checked with my own cases', refutes='t1@1')
        self.assertIn('1 of the 2 refutes', out); self.assertIn('REFUTED: your accepted t1@1', self.h.net('w', 'asks'))
        self.h.gw.reverify_ok = False
        out = self.h.net('r2', 'post', type='finding', text='same: empty input gives wrong labels, verified', refutes='t1')
        self.assertIn('re-check it now', out)
        self.assertTrue(wait(lambda: any(e['outcome'] == 'rolled back' for e in self.h.events('acc_reverify'))))
        self.assertIn('ROLLED BACK', self.h.net('w', 'asks')); self.assertIn('accepted versions of t1', self.h.net('r1', 'file', sub='t1'))

if __name__ == '__main__': unittest.main()
