"""checks: the blind-check slot is inactive where the interface has no finite judge attempts (no candidate, submissions forwarded); with
--set check=on a submit of the owner on its step becomes a candidate; verify / verdict fail -> rejected (no judgment), the author told;
masks: a checker's want holds the author."""
import unittest
from harness import Harness
from net11 import core, checks

class T(unittest.TestCase):
    def test_inactive(self):
        h = Harness({'deal': False})
        try:
            h.gate('a1'); h.net('a1', 'take', sub='t1'); self.assertIn('correct', h.tool('a1', {'cmd': 'submit', 'game': 't1', 'step': 0, 'code': '# SPEED=2'}))
            self.assertEqual(core.S['items'], []); self.assertIn('is not a candidate', h.net('a2', 'candidate', id=1))
        finally: h.close()
    def test_candidate_flow(self):
        h = Harness({'deal': False, 'check': 'on', 'readers': False}, mode='pilot')
        try:
            for a in ('a1', 'a2'): h.gate(a)
            h.net('a1', 'take', sub='t1'); rep = h.tool('a1', {'cmd': 'submit', 'game': 't1', 'step': 0, 'code': 'def f(): return 1'})
            self.assertTrue(rep.get('queued')); self.assertEqual(core.S['items'][0]['status'], 'pending')
            self.assertIn('cannot check your own', h.net('a1', 'verify', id=1))
            self.assertTrue(h.net('a2', 'verify', id=1).startswith('{')); self.assertEqual(checks.checker_want(core.now())['a2'], {'a1'})
            self.assertIn('rejected', h.net('a2', 'verdict', id=1, verdict='fail', reason='returns 1 for every input'))
            self.assertIn('check by a2 FAILED', h.net('a1', 'view'))
        finally: h.close()

if __name__ == '__main__': unittest.main()
