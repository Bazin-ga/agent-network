"""files: `net file --set` (writers only; versions), the SUB-GOAL FILE block delivered once per version / handoff note to the writer (view
or the next reply), the stub afterwards, the block's extra lines (readers / queue) within the cap."""
import unittest
from harness import Harness
from net11 import core, files, gateway as gwy

class T(unittest.TestCase):
    def setUp(self): self.h = Harness({'deal': False}); [self.h.gate(a) for a in ('a1', 'a2')]
    def tearDown(self): self.h.close()
    def test_file_once(self):
        self.assertIn('only the current pilot', self.h.net('a2', 'file', sub='t1', set='x'))
        self.assertTrue(self.h.net('a1', 'take', sub='t1').startswith('ok: you write t1'))
        self.assertIn('is now v1', self.h.net('a1', 'file', sub='t1', set='next: vectorise the inner loop'))
        self.assertIn('`net file t1` to re-read', self.h.net('a1', 'view'))   # its own rewrite counts as received
        self.h.gw.g['t1']['handoff_note'] = 'note from before'; self.h.tick(1)
        v = self.h.net('a1', 'view'); self.assertIn('SUB-GOAL FILE t1 (v1', v); self.assertIn('handoff note', v)
        v2 = self.h.net('a1', 'view'); self.assertIn('`net file t1` to re-read', v2)
        self.assertTrue(any(e['ev'] == 'file_delivered' for e in self.h.events()))
    def test_block_reader_lines(self):
        self.h.net('a1', 'take', sub='t1'); self.h.net('a2', 'probe', sub='t1')
        txt = files.block('a1', gwy.inbound(self.h.gw.summary('t1')) | {'holder': 'a1'}, core.now(), [])[0]
        self.assertIn('readers: a2 (probe', txt)

if __name__ == '__main__': unittest.main()
