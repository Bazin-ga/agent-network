"""netd11: the entry point parses netd10's command line (+ --config / --set), picks the ARCH's configuration from kb/arch.txt, and every
module of the package defines each function once (tools/check_defs.py)."""
import os, subprocess, sys, unittest
from harness import Harness
from net11 import core, netd11

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
class T(unittest.TestCase):
    def test_args_and_arch(self):
        a = netd11.args(['--home', '/x', '--name', 'n', '--count', '3', '--port', '1', '--check', 'auto', '--ask-lease-min', '20', '--set', 'reader_cap=3'])
        self.assertEqual((a.check, a.ask_lease_min, a.set), ('auto', 20.0, ['reader_cap=3']))
        h = Harness(); self.assertEqual(core.C['name'], 'net11'); h.close()
    def test_defined_once(self):
        r = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'tools', 'check_defs.py'), HERE], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout[-800:])

if __name__ == '__main__': unittest.main()
