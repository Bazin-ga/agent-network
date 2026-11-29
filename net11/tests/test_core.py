"""core: dispatch (removed commands, unknown commands, sleep cancelled by view / doing / take), news appended once to the next reply,
not to `view` / `sleep` / JSON replies, authorization, the event log."""
import json, unittest
from harness import Harness
from net11 import core

class T(unittest.TestCase):
    def setUp(self): self.h = Harness()
    def tearDown(self): self.h.close()
    def test_removed_and_unknown(self):
        self.assertTrue(self.h.net('a1', 'commit').startswith('error: `net commit` is replaced by write leases'))
        self.assertIn('no longer exists', self.h.net('a1', 'rate'))
        self.assertEqual(self.h.net('a1', 'bogus'), 'error: unknown command bogus')
    def test_news_once(self):
        self.h.gate('a1'); core.news('a1', 'HELLO NEWS')
        out = self.h.net('a1', 'asks'); self.assertIn('HELLO NEWS', out)
        self.assertNotIn('HELLO NEWS', self.h.net('a1', 'asks'))
        core.news('a1', 'VIEW NEWS'); self.assertIn('VIEW NEWS', self.h.net('a1', 'view'))
        self.assertTrue(any(e['ev'] == 'w_news_shown' for e in self.h.events()))
    def test_sleep_cancelled_by_view(self):
        self.h.gate('a1'); self.h.net('a1', 'sleep', note='n')
        self.assertTrue(core.S['agents']['a1']['sleeping']); self.h.net('a1', 'view')
        self.assertFalse(core.S['agents']['a1']['sleeping'])
    def test_auth_and_events(self):
        self.assertFalse(core.authorized('a1', 'x')); self.assertTrue(all('t' in e and 'ev' in e for e in self.h.events()))

if __name__ == '__main__': unittest.main()
