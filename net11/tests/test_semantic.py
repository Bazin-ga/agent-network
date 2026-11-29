"""semantic: positions from `net doing` and touched items, neighbours, boards (clusters), the `net doing` answer; off -> no neighbours."""
import unittest, numpy as np
from harness import Harness
from net11 import core, semantic

class T(unittest.TestCase):
    def test_positions_neighbors(self):
        h = Harness()
        try:
            for i, v in enumerate(([1, 0, 0], [0.9, 0.1, 0], [0, 1, 0])):
                a = core.agent(f'a{i}'); a['e_doing'] = np.array(v, dtype=np.float32); a['doing'] = f'd{i}'
            self.assertEqual(semantic.neighbors('a0', core.now())[0], 'a1')
            core.S['last_cluster'] = 0; semantic.maybe_recluster(core.now() + 200)
            self.assertEqual(core.S['clusters']['a0'], core.S['clusters']['a1']); self.assertNotEqual(core.S['clusters']['a0'], core.S['clusters']['a2'])
        finally: h.close()
    def test_off(self):
        h = Harness({'semantic': False})
        try: h.gate('a1'); self.assertEqual(semantic.neighbors('a1', core.now()), []); self.assertEqual(h.net('a1', 'doing', doing='x'), 'ok: card updated.')
        finally: h.close()

if __name__ == '__main__': unittest.main()
