"""config: the ARCH configurations, --set overrides, the netd10w test knobs (NETD_*), unknown keys refused."""
import os, unittest
from harness import Harness
from net11 import config

class T(unittest.TestCase):
    def test_configs(self):
        a, b = config.build('net11'), config.build('net11is')
        self.assertFalse(a['islands']); self.assertTrue(b['islands']); self.assertTrue(a['leases'] and a['readers'] and a['splits'] and a['deal'] and a['reverify'])
        self.assertEqual({k for k in a if a[k] != b[k]}, {'islands', 'name'})
    def test_set_and_env(self):
        self.assertEqual(config.build('net11', ['reader_cap=3'])['reader_cap'], 3)
        os.environ['NETD_W_SPLIT_WAIT_S'] = '6'
        try: self.assertEqual(config.build('net11')['split_wait_s'], 6)
        finally: del os.environ['NETD_W_SPLIT_WAIT_S']
        with self.assertRaises(SystemExit): config.build('net11', ['nonsense=1'])
        with self.assertRaises(SystemExit): config.build('net99')   # an unknown name (net12 exists since 2026-11-19)

if __name__ == '__main__': unittest.main()
