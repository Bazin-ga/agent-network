"""pub: public paths named in a finding are linked (pub_link); --files must be public-area paths; an ask's --dir must exist."""
import os, unittest
from harness import Harness
from net11 import core, info

class T(unittest.TestCase):
    def test_links(self):
        h = Harness({'deal': False})
        try:
            h.gate('a1'); os.makedirs(f'{h.home}/open/shared/t1', exist_ok=True); open(f'{h.home}/open/shared/t1/x.py', 'w').write('1')
            out = h.net('a1', 'post', type='finding', text='see /run/coral/open/shared/t1/x.py for the kernel', sub='t1')
            self.assertIn('Linked 1 public path', out); self.assertEqual(info.mem(1)['pub'], ['/run/coral/open/shared/t1/x.py'])
            self.assertIn('takes public-area paths', h.net('a1', 'post', type='finding', text='y', pub=['/etc/passwd']))
            self.assertIn('Its material', h.net('a1', 'ask', task='t', done='d', sub='t1', dir='/run/coral/open/shared/t1'))
        finally: h.close()

if __name__ == '__main__': unittest.main()
