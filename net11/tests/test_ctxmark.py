"""ctxmark (net12's ctx_new_item; ctxrot-prep 2026-11-19): a write lease on an item the agent never held marks it (RUN/kb/ctxrot/<agent>/mark,
event ctx_mark) via take / deal / claim / handover, for sub-goals and asks; a re-take of an item it held before is no mark; a mark within
ctx_new_item_gap_s after the agent's last rotation (reported on POST /ctx) has rotate=false; 'below' does not start the gap; POST /ctx 'fresh'
renews the agent's lease on the item (an interface that keeps leases, an exclusive interface without leases, the netd's own lease, an ask) or
answers 'lost'; the endpoint is served over HTTP with the agent's token; with the key off (net12 --set ctx_new_item=false, net11g, net11)
nothing of it exists: no marks, no directory, no endpoint, no state."""
import hashlib, hmac, json, os, threading, unittest, urllib.error, urllib.request
from harness import Harness
from net11 import asks, core, gateway as gwy, info, leases


def marks(h): return [(e['agent'], e['item'], e['via'], e['seq'], e['rotate']) for e in h.events('ctx_mark')]
def mark_file(h, ag):
    p = os.path.join(h.home, 'kb', 'ctxrot', ag, 'mark')
    return json.load(open(p)) if os.path.exists(p) else None
def post(ag, d): return core.POSTS['/ctx'](ag, d)
def mine(ag): return leases.sub_of(ag, gwy.subgoals(), core.now())


class Off(unittest.TestCase):
    def test_off(self):
        for name, sets in (('net12', {'ctx_new_item': False, 'plan': False}), ('net11g', {}), ('net11', {'deal': False})):
            h = Harness(sets, name=name)
            try:
                for a in ('a1', 'a2'): h.gate(a)
                k = mine('a1') or 't1'
                if not mine('a1'): h.net('a1', 'take', sub=k)
                h.net('a1', 'release', sub=k, note='n'); h.tick(5); h.net('a1', 'take', sub=[x for x in ('t1', 't2', 't3') if x != k and not leases.writer(gwy.sub_get(x), core.now())][0])
                self.assertTrue(h.events('lease_take'), name)
                self.assertEqual(h.events('ctx_mark'), [], name); self.assertFalse(os.path.exists(os.path.join(h.home, 'kb', 'ctxrot')), name)
                self.assertNotIn('/ctx', core.POSTS, name); self.assertNotIn('ctxm', core.S, name)
            finally: h.close()


class Marks(unittest.TestCase):
    def setUp(self): self.h = Harness({'plan': False, 'deal': False}, name='net12', count=4)
    def tearDown(self): self.h.close()

    def test_new_item_only(self):
        h = self.h; h.gate('a1'); h.gate('a2')
        self.assertTrue(h.net('a1', 'take', sub='t1').startswith('ok: you write t1'))
        m = mark_file(h, 'a1')
        self.assertEqual((m['seq'], m['item'], m['via'], m['tokens'], m['gap_s'], m['rotate']), (1, 't1', 'take', 200000, 900, True))
        self.assertEqual(marks(h), [('a1', 't1', 'take', 1, True)])
        h.net('a1', 'release', sub='t1', note='n'); h.tick(5); h.net('a1', 'take', sub='t2'); h.net('a1', 'release', sub='t2', note='n'); h.tick(5)
        self.assertTrue(h.net('a1', 'take', sub='t1').startswith('ok: you write t1'))           # held before: a re-take, no mark
        self.assertEqual(marks(h), [('a1', 't1', 'take', 1, True), ('a1', 't2', 'take', 2, True)]); self.assertEqual(mark_file(h, 'a1')['seq'], 2)
        h.net('a1', 'release', sub='t1', note='n'); h.tick(5); h.net('a2', 'take', sub='t1')     # new to a2: its own first mark
        self.assertEqual(marks(h)[-1], ('a2', 't1', 'take', 1, True)); self.assertEqual(mark_file(h, 'a2')['item'], 't1')
        self.assertEqual(len(h.events('lease_take')), 4)   # t1, t2, t1 again (a1); t1 (a2)

    def test_vias_claim_handover_ask(self):
        h = self.h
        for a in ('a1', 'a2', 'a3', 'a4'): h.gate(a)
        self.assertTrue(h.tool('a1', {'cmd': 'claim', 'game': 't1'}).get('ok'))                  # the task tool's claim through the pass-through
        self.assertIn('#1 in t1', h.net('a3', 'queue', item='t1'))
        h.net('a1', 'release', sub='t1', note='n')
        for k, ag in leases.tick(core.now()): leases.handover(k, ag)                              # passes to a3 from its queue
        self.assertEqual(mine('a3'), 't1')
        self.assertTrue(h.net('a4', 'ask', task='write a checker', done='a script', sub='t2').startswith('ok: ask #'))
        i = next(m['id'] for m in core.S['mems'] if asks.is_ask(m))
        self.assertTrue(h.net('a2', 'take', id=i).startswith(f'ok: you took #{i}'))
        self.assertIn(f'#1 in ask #{i}', h.net('a1', 'queue', item=str(i)))
        h.net('a2', 'drop', id=i)
        with core.LOCK: leases.tick(core.now())                                                   # the open ask passes to a1 from its queue
        self.assertEqual(info.mem(i)['taker'], 'a1')
        self.assertEqual(marks(h), [('a1', 't1', 'claim', 1, True), ('a3', 't1', 'handover', 1, True), ('a2', f'#{i}', 'take', 1, True),
                                    ('a1', f'#{i}', 'handover', 2, True)])

    def test_gap_and_reports(self):
        h = self.h; h.gate('a1')
        h.net('a1', 'take', sub='t1')
        self.assertEqual(post('a1', {'op': 'measure', 'seq': 1, 'item': 't1', 'ctx': 120000, 'decision': 'below', 'where': 'session'}), {'ok': True})
        h.net('a1', 'release', sub='t1', note='n'); h.tick(60); h.net('a1', 'take', sub='t2')    # 'below' started no gap
        self.assertEqual(marks(h)[-1], ('a1', 't2', 'take', 2, True))
        h.tick(10); post('a1', {'op': 'measure', 'seq': 2, 'item': 't2', 'ctx': 250000, 'decision': 'rotate', 'where': 'session'})
        h.net('a1', 'release', sub='t2', note='n'); h.tick(300); h.net('a1', 'take', sub='t3')   # 300 s after the rotation: within the gap
        self.assertEqual(marks(h)[-1], ('a1', 't3', 'take', 3, False)); self.assertFalse(mark_file(h, 'a1')['rotate'])
        self.assertEqual(h.events('ctx_mark')[-1]['gap_left_s'], 600)
        h.net('a1', 'release', sub='t3', note='n'); h.tick(5); h.gate('a2'); h.net('a2', 'take', sub='t1')   # new to a2: no gap of its own
        self.assertEqual(marks(h)[-1], ('a2', 't1', 'take', 1, True))
        ms = h.events('ctx_measure')
        self.assertEqual([(e['agent'], e['item'], e['seq'], e['ctx'], e['tokens'], e['decision'], e['where']) for e in ms],
                         [('a1', 't1', 1, 120000, 200000, 'below', 'session'), ('a1', 't2', 2, 250000, 200000, 'rotate', 'session')])
        self.assertEqual([e['after_s'] for e in ms], [0.0, 10.0])
        self.assertFalse(post('a1', {'op': 'measure', 'seq': 3, 'decision': 'maybe'})['ok']); self.assertFalse(post('a1', {'op': 'other'})['ok'])

    def test_gap_expires(self):
        h = self.h; h.gate('a1')
        h.net('a1', 'take', sub='t1'); post('a1', {'op': 'measure', 'seq': 1, 'ctx': 300000, 'decision': 'rotate', 'where': 'start'})
        h.net('a1', 'release', sub='t1', note='n'); h.tick(901); h.net('a1', 'take', sub='t2')
        self.assertEqual(marks(h)[-1], ('a1', 't2', 'take', 2, True))


class Deal(unittest.TestCase):
    def test_deal_at_release(self):
        h = Harness({'plan': False}, name='net12', count=3)
        try:
            for a in ('a1', 'a2', 'a3'): h.gate(a)
            got = [(a, mine(a)) for a in ('a1', 'a2', 'a3')]
            self.assertTrue(all(k for _, k in got))
            self.assertEqual(sorted(marks(h)), sorted((a, k, 'deal', 1, True) for a, k in got))
        finally: h.close()


class Fresh(unittest.TestCase):
    def go(self, mode):
        h = Harness({'plan': False, 'deal': False}, name='net12', mode=mode); h.gate('a1'); h.gate('a2'); return h

    def test_interface_lease(self):   # an interface that keeps leases (1200 s): renewed from the fresh start
        h = self.go('lease')
        try:
            h.net('a1', 'take', sub='t1'); u0 = h.gw.g['t1']['lease_until']; h.tick(600)
            self.assertEqual(post('a1', {'op': 'fresh', 'seq': 1, 'item': 't1', 'note': 'written'}), {'ok': True, 'lease': 'renewed'})
            self.assertEqual(h.gw.g['t1']['lease_until'], u0 + 600)
            h.tick(1000); self.assertEqual(leases.writer(gwy.sub_get('t1'), core.now()), 'a1')        # 1600 s after the take: still a1's
            e = h.events('ctx_fresh')[-1]; self.assertEqual((e['agent'], e['item'], e['seq'], e['note'], e['lease'], e['after_s']), ('a1', 't1', 1, 'written', 'renewed', 600.0))
        finally: h.close()

    def test_claim_idle_clock(self):   # an exclusive interface without leases: its idle clock restarts (a claim in the agent's name)
        h = self.go('pilot')
        try:
            h.net('a1', 'take', sub='t1'); h.tick(800)
            self.assertEqual(post('a1', {'op': 'fresh', 'seq': 1, 'note': 'written'})['lease'], 'renewed')
            h.tick(800); self.assertEqual(leases.writer(gwy.sub_get('t1'), core.now()), 'a1')        # 1600 s after the take
            h.tick(101); self.assertIsNone(leases.writer(gwy.sub_get('t1'), core.now()))             # 901 s after the fresh start: lapsed as usual
        finally: h.close()

    def test_netd_lease(self):   # an interface whose items are not exclusive: the netd's own lease
        h = self.go('nx')
        try:
            h.net('a1', 'take', sub='t1'); h.tick(1000)
            self.assertEqual(post('a1', {'op': 'fresh', 'seq': 1, 'note': 'missing'})['lease'], 'renewed')
            h.tick(1000); leases.tick(core.now()); self.assertEqual(gwy.sub_get('t1')['holder'], 'a1')
        finally: h.close()

    def test_ask_and_lost(self):
        h = self.go('lease')
        try:
            h.net('a2', 'ask', task='write a checker', done='a script', sub='t2'); i = next(m['id'] for m in core.S['mems'] if asks.is_ask(m))
            h.net('a1', 'take', id=i); h.tick(1000)
            self.assertEqual(post('a1', {'op': 'fresh', 'seq': 1, 'note': 'written'})['lease'], 'renewed')
            h.tick(1000); asks.tick(core.now()); self.assertEqual(info.mem(i)['taker'], 'a1')
            h.net('a1', 'drop', id=i); h.net('a1', 'take', sub='t1'); h.net('a1', 'release', sub='t1', note='n')
            self.assertEqual(post('a1', {'op': 'fresh', 'seq': 2, 'note': 'written'})['lease'], 'lost')
            self.assertEqual(post('a2', {'op': 'fresh', 'note': 'written'})['lease'], 'none')                 # no mark, no item
        finally: h.close()


class Http(unittest.TestCase):
    def test_endpoint(self):
        h = Harness({'plan': False, 'deal': False}, name='net12')
        srv = core.Server(('127.0.0.1', 0), core.H); threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            h.gate('a1'); h.net('a1', 'take', sub='t1')
            def call(ag, tok, d):
                r = urllib.request.Request(f'http://127.0.0.1:{srv.server_address[1]}/ctx', data=json.dumps(d).encode(), headers={'X-Net-Agent': ag, 'X-Net-Token': tok})
                try: return json.load(urllib.request.urlopen(r, timeout=10))
                except urllib.error.HTTPError as e: return {'http': e.code}
            tok = hmac.new(b'nsec', b'a1', hashlib.sha256).hexdigest()
            self.assertEqual(call('a1', tok, {'op': 'measure', 'seq': 1, 'item': 't1', 'ctx': 5, 'decision': 'below', 'where': 'session'}), {'ok': True})
            self.assertEqual(call('a1', 'bad', {'op': 'measure', 'seq': 1, 'decision': 'below'}), {'http': 403})
            self.assertEqual(len(h.events('ctx_measure')), 1)
        finally: srv.shutdown(); h.close()


if __name__ == '__main__': unittest.main()
