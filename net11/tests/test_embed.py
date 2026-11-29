"""embed: with no module that needs vectors (semantic and islands off) or --embed none nothing is sent and vectors are None."""
import unittest
from harness import Harness
from net11 import core, embed

class T(unittest.TestCase):
    def test_off(self):
        h = Harness({'semantic': False})
        try:
            self.assertIsNone(embed.URL); self.assertEqual(embed.embed(['a', 'b']), [None, None]); self.assertEqual(embed.cos(None, None), 0.0)
            h.gate('a1'); self.assertTrue(h.net('a1', 'post', type='finding', text='a finding with no vectors').startswith('ok: posted #1'))
            self.assertEqual([e for e in h.events('embed')], [])
            self.assertIn('#1', h.net('a1', 'search', q='vectors'))   # lexical search without vectors
        finally: h.close()

if __name__ == '__main__': unittest.main()
