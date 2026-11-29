"""islands: the first openers are released, the rest held; proposals (masked), the last proposer synthesises; the final split creates
islands owning the sub-goals; the gate fills islands with room; a lease on another island's sub-goal is refused (take / claim / deliver);
sub-islands of sub-goals nobody writes; neighbours; join with / without a reason; blind checks by other islands."""
import json, unittest
from harness import Harness
from net11 import core, islands, gateway as gwy

def split(*blocks): return json.dumps({'blocks': [{'title': t, 'deliverables': d, 'share': s} for t, d, s in blocks]})
class T(unittest.TestCase):
    def test_islands(self):
        h = Harness({'deal': False}, tasks=('t1', 't2', 't3', 't4'), count=6, name='net11is')
        try:
            self.assertEqual([h.gate(a) for a in ('o1', 'o2', 'o3', 'f1')], [True, True, True, False])
            self.assertIn('OPENING', h.net('o1', 'view')); self.assertEqual(islands.opener_masks(core.now(), [])['o1'], {'o2', 'o3'})
            P = split(('graphs', ['t1', 't2'], 0.5), ('linear algebra', ['t3', 't4'], 0.5))
            self.assertIn('Proposals in: 1 of 3', h.net('o1', 'split', item='', plan=P)); h.net('o2', 'split', item='', plan=P)
            out = h.net('o3', 'split', item='', plan=split(('a', ['t1'], 0.3), ('b', ['t2', 't3', 't4'], 0.7)))
            self.assertIn('yours was the last', out)
            self.assertIn('error: proposals are closed', h.net('o1', 'split', item='', plan=P))
            out = h.net('o3', 'split', item='', plan=P); self.assertIn('the split is final: 2 islands', out)
            self.assertEqual(core.S['isl']['owner'], {'t1': 'I1', 't2': 'I1', 't3': 'I2', 't4': 'I2'})
            self.assertTrue(h.gate('f1')); f1 = islands.member('f1'); self.assertIn(f1, ('I1', 'I2'))
            other = 't3' if f1 == 'I1' else 't1'
            self.assertIn('belongs to island', h.net('f1', 'take', sub=other)); self.assertIn('belongs to island', h.tool('f1', {'cmd': 'claim', 'game': other})['error'])
            mine = 't1' if f1 == 'I1' else 't3'; self.assertTrue(h.net('f1', 'take', sub=mine).startswith('ok: you write'))
            self.assertIn(islands.member('o1') and 'ISLAND', h.net('o1', 'view'))
            free = 't2' if f1 == 'I1' else 't4'
            self.assertIn('sub-island I3', h.net('f1', 'island', op='split', title='the rest', items=free))
            self.assertIn('I3', islands.nbrs(f1)); self.assertIn('not moved: you write', h.net('f1', 'island', op='join', id='I2' if f1 == 'I1' else 'I1', why=''))
            self.assertTrue(any(e['ev'] == 'island_redirect' for e in h.events()))
        finally: h.close()

if __name__ == '__main__': unittest.main()


class Parts(unittest.TestCase):   # the opening's parsing, majority merge, timeouts, stall and dissolution
    def test_parse_majority_timeouts(self):
        h = Harness({'deal': False}, tasks=('t1', 't2', 't3', 't4'), count=6, name='net11is')
        try:
            self.assertIn('not valid JSON', islands.parse('{oops')[1]); self.assertIn('non-empty "blocks"', islands.parse('{"blocks": []}')[1])
            b, _ = islands.parse('```json\n[{"name": "x", "items": "t1, T2"}]\n```'); self.assertEqual(b[0]['items'], ['t1', 'T2'])
            for a in ('o1', 'o2', 'o3'): h.gate(a)
            I = core.S['isl']; pool = I['islands']['I0']['deliverables']
            c, rep = islands.clean([dict(b[0])], pool); self.assertEqual(c[0]['items'], ['t1', 't2']); self.assertEqual(rep['missing'], ['t3', 't4'])
            A = [{'title': 'a', 'items': ['t1', 't2'], 'share': None}, {'title': 'b', 'items': ['t3', 't4'], 'share': None}]
            B = [{'title': 'a2', 'items': ['t1', 't2', 't3'], 'share': None}, {'title': 'b2', 'items': ['t4'], 'share': None}]
            m = islands.majority([A, A, B], pool); self.assertEqual(sorted(sorted(x['items']) for x in m), [['t1', 't2'], ['t3', 't4']])
            h.net('o1', 'split', item='', plan=json.dumps({'blocks': A})); h.tick(500)
            fin = islands.tick(core.now()); self.assertEqual(fin[0], 'single')   # one proposal after the proposal time: final as it is
            self.assertIn('the split is final: 2 islands', islands.finalize(*fin))
            iid = islands.member('o1'); x = islands.isl(iid)
            h.tick(1900); islands.tick(core.now()); self.assertTrue(x.get('stalled_t'))   # no accepted progress for 30 min with members
            for k in x['deliverables']: h.gw.g[k]['value'] = 0.0
            h.tick(1); islands.tick(core.now()); self.assertEqual(x['state'], 'done'); self.assertTrue(h.events('island_state'))
        finally: h.close()
