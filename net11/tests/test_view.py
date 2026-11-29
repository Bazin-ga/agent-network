"""view: sections and the cap (2,500 chars without the file blocks), SUB-GOALS (free items most valuable first, then written ones with open
reader work), NETWORK SIZE with the useful slots, no pressure (no P=), the 'view' event with the fields the analysis scripts read."""
import unittest
from harness import Harness
from net11 import core

class T(unittest.TestCase):
    def test_view(self):
        h = Harness({'deal': False})
        try:
            for a in ('a1', 'a2'): h.gate(a)
            h.gw.g['t2']['value'] = 0.2; h.net('a1', 'take', sub='t1'); v = h.net('a2', 'view')
            self.assertTrue(v.startswith('== net view · a2')); self.assertIn('SUB-GOALS: 2 free, 1 written', v); self.assertIn('useful slots:', v)
            self.assertNotIn('P=', v); self.assertLess(v.index('  t3 v=1.00'), v.index('  t2 v=0.20')); self.assertIn('t1 v=1.00 · written by a1', v)
            e = h.events('view')[-1]
            for f in ('agent', 'chars', 'dropped', 'file_chars', 'asks', 'tips', 'took', 'useful', 'online'): self.assertIn(f, e)
            self.assertLessEqual(e['chars'], 2500)
        finally: h.close()

if __name__ == '__main__': unittest.main()
