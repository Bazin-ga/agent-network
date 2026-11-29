"""gateway: the cached state ('@' pilots are not pilots), value / done, identity tokens, admin errors as data, the pass-through hooks in
order (pre answers instead of forwarding; post sees the reply)."""
import unittest
from harness import Harness
from net11 import core, gateway as gwy

class T(unittest.TestCase):
    def setUp(self): self.h = Harness()
    def tearDown(self): self.h.close()
    def test_state(self):
        sg = gwy.subgoals(); self.assertEqual([g['item'] for g in sg], ['t1', 't2', 't3'])
        self.assertEqual(gwy.sub_value({'value': 2}), 1.0); self.assertEqual(gwy.sub_value({}), 1.0); self.assertTrue(gwy.sub_done({'state': 'WIN', 'value': 1}))
        self.h.gw.g['t1']['pilot'] = 'a1@t1'; gwy.refresh(); self.assertIsNone(gwy.sub_get('t1')['holder'])
    def test_api_admin(self):
        self.assertTrue(gwy.api('a1', {'cmd': 'claim', 'item': 't1'}).get('ok'))
        self.assertEqual(gwy.admin('POST', '/nope', {})['http'], 404)
        self.assertTrue(gwy.unknown_sub('x', gwy.subgoals()).startswith("error: unknown sub-goal 'x'"))
    def test_hook_order(self):
        names = [h.__module__ for h in gwy.HOOKS]; self.assertEqual(names, ['net11.checks', 'net11.leases', 'net11.reverify'])

if __name__ == '__main__': unittest.main()
