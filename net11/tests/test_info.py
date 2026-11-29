"""info: findings (summary split, detail, the informational note), --uses / --resolves, refuting a finding needs --attempt, typed --refutes
targets (unknown token: nothing posted), strength and the global layer, show / search / get, tools (versions, refuted dependency warning)."""
import base64, unittest
from harness import Harness
from net11 import core, info

class T(unittest.TestCase):
    def setUp(self): self.h = Harness(); self.h.gate('a1'); self.h.gate('a2')
    def tearDown(self): self.h.close()
    def test_post_split_and_note(self):
        long = 'This is a long first sentence about the cache layout that matters. ' * 5
        out = self.h.net('a1', 'post', type='finding', text=long)
        self.assertTrue(out.startswith('ok: posted #1')); self.assertIn('note: summary was', out)
        m = info.mem(1); self.assertLessEqual(len(m['text']), info.SUMMARY_MAX); self.assertTrue(m['detail'])
    def test_refutes(self):
        self.h.net('a1', 'post', type='finding', text='rule A holds')
        self.assertIn('needs --attempt', self.h.net('a2', 'post', type='finding', text='no it does not', refutes='1'))
        self.assertIn('nothing was posted', self.h.net('a2', 'post', type='finding', text='x', refutes='zz9'))
        out = self.h.net('a2', 'post', type='finding', text='rule A fails on n=0', refutes='1', attempt='abcdef12')
        self.assertIn('refuted #1', out); self.assertEqual(info.mem(1)['refuted_by'], 2)
    def test_uses_strength_facts(self):
        self.h.net('a1', 'post', type='finding', text='use numpy einsum'); self.h.net('a2', 'post', type='finding', text='built on it', uses='1')
        info.update_facts(core.now()); self.assertEqual(core.S['facts'], [1])
        self.assertIn('strength', self.h.net('a2', 'show', id=1))
    def test_tools(self):
        d = base64.b64encode(b'print(1)').decode()
        self.assertIn('tool T1 added', self.h.net('a1', 'tool_add', name='p', purpose='prints', data=d, filename='p.py', facts='1'))
        self.assertIn('T1', self.h.net('a2', 'tool_list'))
        self.assertTrue(self.h.net('a2', 'tool_get', id=1).startswith('{'))

if __name__ == '__main__': unittest.main()
