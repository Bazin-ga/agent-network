"""netr unit tests: the 15 mechanisms on the three kinds of task the runs use (a judge-hidden big goal with merge-gated
deliveries: mode 'nxh'; an interface that keeps leases: 'lease'; exclusive holders: 'pilot')."""
import json, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness
from netr import board, core, deal, effort, info, plan, seat

PLANS = [{'uses': [{'use': 'convert a video file to another container', 'area': 'containers', 'cmd': 'ffmpeg -i a.mp4 b.mkv'}],
          'blocks': [{'title': 'containers', 'deliverables': ['mp4 demux', 'mkv mux', 'avi mux'], 'share': 0.6, 'areas': ['containers']},
                     {'title': 'audio', 'deliverables': ['flac encoder', 'wav io', 'resampler', 'volume', 'pcm formats', 'channel maps', 'dither'], 'share': 0.4}]}] * 3
ALL = ['a1', 'a2', 'a3', 'a4', 'a5', 'a6']
def opened():   # a judge-hidden big goal: 3 planners, the others held, then the final plan's parts
    h = harness.Harness(mode='nxh', tasks=('big',), count=6)
    for a in ALL: h.gate(a)
    for a in ('a1', 'a2', 'a3'): h.net(a, 'plan', plan=json.dumps(PLANS[0]))
    h.net('a3', 'plan', plan=json.dumps(PLANS[0]))
    for a in ALL[3:]: h.gate(a)
    return h
def parts(): return [m for m in core.S['mems'] if m.get('plan_block')]
def box(a): return '\n'.join(x['text'] for x in core.S['inbox'].get(a, {}).get('q', []))


class Hidden(unittest.TestCase):
    def test_opening_parts_tiers_by_share_and_claims(self):
        h = opened()
        try:
            self.assertTrue(plan.final()); p = parts(); self.assertEqual(len(p), 10)
            self.assertEqual({m['tier'] for m in p if m['plan_block'] == 'B1'}, {'high'}); self.assertEqual({m['tier'] for m in p if m['plan_block'] == 'B2'}, {'mid'})
            self.assertEqual(len(core.S['seat']['uses']), 1); self.assertEqual(len(core.S['seat']['uses'][0]['by']), 3)   # the same use named by 3 planners
            self.assertIn('not accepted: on big you deliver what you have claimed', h.tool('a4', {'cmd': 'submit', 'game': 'big', 'code': 'SPEED=2'})['error'])
            self.assertIn('ok: you took', h.net('a4', 'take', id=p[0]['id']))
            r = h.tool('a4', {'cmd': 'submit', 'game': 'big', 'code': 'SPEED=2'}); self.assertTrue(r['correct'])
            self.assertEqual(p[0]['work'][0]['agent'], 'a4'); self.assertEqual([e['claim'] for e in h.events('deliver')], [p[0]['id']])
            out = h.net('a5', 'claim', text='a new thing nobody planned'); self.assertIn('is on the plan (tier mid)', out); self.assertIn('ok: you took', out)
        finally: h.close()
    def test_deal_by_tier_folded_not_offered_and_hypotheses(self):
        h = opened()
        try:
            p = parts(); h.bg(); self.assertEqual(core.S['seat']['cur']['why'], 'the opening: the map by use') if core.S['seat']['cur'] else None
            with core.LOCK: seat.tick(core.now())
            s = core.S['seat']['cur']['agent']; self.assertIn('PLANNER SEAT, round 1', box(s))
            self.assertIn('ok: D1: fold', h.net(s, 'mark', kind='fold', item=str(p[0]['id']), basis='a duplicate of the mkv item')); self.assertTrue(p[0]['folded'])
            self.assertIn('ok: D2: tier', h.net(s, 'mark', kind='tier', item=f"#{p[5]['id']}", text='high', basis='the most common uses need it')); self.assertEqual(p[5]['tier'], 'high')
            r = h.net(s, 'mark', kind='progress', text='mp4 cannot be opened: no video asset is bundled, so hidden tests can only reach this if they make one', area='containers')
            self.assertIn('as an open hypothesis', r); self.assertIn('[hypothesis D3: open]', h.net(s, 'ledger'))
            h.net(s, 'mark', kind='done')
            other = next(a for a in ALL if a != s and not board.held(a))
            with core.LOCK: d = deal.deal(other, core.now(), 'test')
            self.assertNotEqual(d['key'], p[0]['id']); self.assertEqual(board.mem(d['key'])['tier'], 'high')
            with core.LOCK: self.assertNotIn(p[0]['id'], [m['id'] for m in board.for_agent(other, core.now(), None)])
            x = next(a for a in ALL if a not in (s, other) and not board.held(a)); h.net(x, 'take', id=p[6]['id'])
            out = h.net(x, 'post', type='finding', text='not possible: the reference refuses this input entirely', resolves=str(p[6]['id']))
            self.assertIn('stays open', out); self.assertEqual(p[6]['status'], 'taken'); self.assertEqual(p[6]['hyp']['kind'], 'cannot')
        finally: h.close()


class Visible(unittest.TestCase):
    def test_lease_deal_at_release_delivery_and_effort_due(self):
        h = harness.Harness(mode='lease', tasks=('t1', 't2', 't3', 't4', 't5', 't6', 't7'), count=4, sets={'renew_t_s': 600})
        try:
            for a in ('a1', 'a2', 'a3', 'a4'): self.assertTrue(h.gate(a), a)
            for a in ('a1', 'a2', 'a3'): h.net(a, 'plan', plan=json.dumps({'blocks': [{'title': 'all', 'deliverables': ['t1', 't2', 't3', 't4', 't5', 't6', 't7']}]}))
            h.net('a3', 'plan', plan=json.dumps({'blocks': [{'title': 'all', 'deliverables': ['t1', 't2', 't3', 't4', 't5', 't6', 't7']}]}))
            h.bg(); sg = __import__('netr.gateway', fromlist=['x']).subgoals(); held = {a: board.lease_of(a, sg, core.now()) for a in ('a1', 'a2', 'a3', 'a4')}
            self.assertTrue(all(v and v[0] == 'sub' for v in held.values()), held)
            a, k = 'a1', held['a1'][1]
            r = h.tool(a, {'cmd': 'submit', 'game': k, 'code': 'SPEED=3'}); self.assertTrue(r['correct'])
            other = next(x for x in held if x != a); r = h.tool(other, {'cmd': 'submit', 'game': k, 'code': 'SPEED=9'}); self.assertIn('error', r)
            for _ in range(15): h.tick(60); h.bg()
            self.assertTrue(h.events('renew_due'), 'no LEASE DUE after T of effort with untried items')
            due = h.events('renew_due')[0]; w = due['agent']
            self.assertIn('ok: you keep', h.net(w, 'keep', item=due['item'], why='the next minutes will pay off: one rule left to fit'))
        finally: h.close()
    def test_findings_corrections_inbox_and_dormancy(self):
        h = harness.Harness(mode='pilot', tasks=('t1',), count=4)
        try:
            for a in ('a1', 'a2', 'a3', 'a4'): h.gate(a)
            r = h.net('a1', 'post', type='finding', text='rule: the blue box always moves two cells', attempt='abc1234'); i = int(r.split('#')[1].split(' ')[0])
            h.net('a2', 'show', id=i)
            self.assertIn('refuted', h.net('a3', 'post', type='finding', text='the blue box moves three cells after a reset', attempt='def5678', refutes=str(i)))
            self.assertIn('CORRECTION', box('a1')); self.assertIn('CORRECTION', box('a2'))
            self.assertIn('unverified hypothesis', h.net('a4', 'post', type='finding', text='level 5 cannot be solved within the budget'))
            self.assertEqual(h.events('hypothesis')[-1]['author'], 'a4')
            h.tick(30); v = h.net('a4', 'view'); self.assertIn('NETWORK SIZE', v)
            self.assertIn('ok: you are dormant', h.net('a1', 'sleep'))
        finally: h.close()


class Cli(unittest.TestCase):
    def test_parse(self):
        import importlib.util, importlib.machinery
        p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bin', 'net')
        spec = importlib.util.spec_from_loader('netcli', importlib.machinery.SourceFileLoader('netcli', p)); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        self.assertEqual(m.parse('post', ['finding', 'a', 'b', '--uses', '3,7', '--files', '/x']), {'type': 'finding', 'text': 'a b', 'uses': '3,7', 'pub': '/x'})
        self.assertEqual(m.parse('mark', ['tier', '#23', 'high', '--basis', 'why']), {'kind': 'tier', 'item': '#23', 'text': 'high', 'basis': 'why'})
        self.assertEqual(m.parse('mark', ['new', 'mp4', 'demux', '--area', 'c']), {'kind': 'new', 'text': 'mp4 demux', 'area': 'c'})
        self.assertEqual(m.parse('ledger', ['--uses']), {'uses': True}); self.assertEqual(m.parse('take', ['t3']), {'sub': 't3'})
        self.assertEqual(m.parse('claim', ['do', 'the', 'thing']), {'text': 'do the thing'})


class Texts(unittest.TestCase):   # the agents' texts follow the switches: all on = the sources unchanged; an off mechanism's commands never appear
    OFFCFG = {'L3': {'board': 0, 'plan': 0, 'seat': 0, 'effort': 0, 'dormancy': 0}, 'L4': {'plan': 0, 'seat': 0, 'effort': 0, 'dormancy': 0},
              'noseat': {'seat': 0}, 'nosem': {'semantic': 0}}
    GONE = {'board': ('net claim', 'net take', 'net drop', 'net release', 'net ask', 'net close', 'net file', '--resolves', 'STARTING POINT', 'NEXT ITEM', 'ITEMS FOR YOU'),
            'effort': ('net keep', 'LEASE DUE'), 'plan': ('net plan', 'PLAN'), 'seat': ('net ledger', 'net mark', 'net report', 'net object'),
            'dormancy': ('net sleep', 'DORMANCY', 'WOKEN', 'NETWORK SIZE', 'dormant'), 'semantic': ('closest findings', 'neighbours', 'NEIGHBORS', 'NEAR FINDINGS')}
    D = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    def src(self):
        from netr import view
        return dict({n: open(f'{self.D}/{n}.md').read() for n in ('prompt', 'reflect', 'pivot')}, help=view.HELP)
    def test_all_on_unchanged_and_off_commands_gone(self):
        from netr import prompt
        S = self.src()
        for n, t in S.items(): self.assertEqual(prompt.render(n, t, set()), t, n)
        for cfg, sets in self.OFFCFG.items():
            off = prompt.off_set(sets)
            for n, t in S.items():
                r = prompt.render(n, t, off)
                for k in off:
                    for w in self.GONE[k]: self.assertNotIn(w, r, f'{cfg} {n}: {w!r}')
                if n != 'help' and os.path.exists(f'{self.D}/{n}-{cfg}.md'): self.assertEqual(open(f'{self.D}/{n}-{cfg}.md').read(), r, f'{n}-{cfg}.md is stale')
    def test_the_planners_text_follows_the_seat(self):   # the uses (the seat's map) are asked for only when the seat runs
        from netr import plan
        for sets, want in (({}, True), ({'seat': 0}, False)):
            h = harness.Harness(mode='nxh', tasks=('big',), count=6, sets=sets)
            try:
                h.gate('a1')
                with core.LOCK: t = plan.plan_text('a1', core.now())
                self.assertEqual("planner seat" in t, want, sets); self.assertEqual('"uses"' in t, want, sets)
            finally: h.close()
    def test_view_and_help_follow_the_switches(self):
        h = harness.Harness(mode='pilot', tasks=('t1',), count=4, sets={'dormancy': 0, 'board': 0})
        try:
            for a in ('a1', 'a2'): h.gate(a)
            v, hp = h.net('a1', 'view'), h.net('a1', 'help')
            for w in self.GONE['dormancy'] + self.GONE['board']: self.assertNotIn(w, v + hp, w)
            self.assertIn('net post finding', hp); self.assertIn('SUB-GOALS', v)
        finally: h.close()


if __name__ == '__main__': unittest.main()
