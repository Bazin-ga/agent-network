"""leases: take / one lease per agent / refusal worded (who, until when, how to help) / release with a note / queue and handover (proposers
first) / expiry -> the writer told / a dormant writer's lease ends; the pass-through refuses a second claim and words the gateway's refusal;
the netd's own lease on a non-exclusive interface (refuses non-writers' deliveries untimed, renewed by judged deliveries, expires); pilots."""
import unittest
from harness import Harness
from net11 import core, leases, gateway as gwy

class T(unittest.TestCase):
    def test_take_refuse_queue_handover(self):
        h = Harness({'deal': False})
        try:
            for a in ('a1', 'a2', 'a3'): h.gate(a)
            self.assertTrue(h.net('a1', 'take', sub='t1').startswith('ok: you write t1'))
            self.assertIn('one write lease at a time', h.net('a1', 'take', sub='t2'))
            r = h.net('a2', 'take', sub='t1'); self.assertIn('t1 is written by a1', r); self.assertIn('queue for it', r)
            self.assertIn('#1 in t1', h.net('a2', 'queue', item='t1')); self.assertIn('#2 in t1', h.net('a3', 'queue', item='t1'))
            rep = h.tool('a3', {'cmd': 'submit', 'game': 't1', 'code': '# SPEED=2'}); self.assertIn('not accepted: t1 is written by a1', rep['error'])
            self.assertIn('passes to a2', h.net('a1', 'release', sub='t1', note='use blocking'))
            for k, ag in leases.tick(core.now()): leases.handover(k, ag)
            gwy.refresh(); self.assertEqual(gwy.sub_get('t1')['holder'], 'a2'); self.assertTrue(h.events('handover'))
            self.assertIn('HANDOVER: t1 passed to you', h.net('a2', 'view'))
        finally: h.close()
    def test_expiry(self):
        h = Harness({'deal': False})
        try:
            h.gate('a1'); h.net('a1', 'take', sub='t1'); h.tick(1300); leases.tick(core.now())
            self.assertEqual([e['how'] for e in h.events('lease_end')], ['expired']); self.assertIn('YOUR LEASE ON t1 ENDED', h.net('a1', 'view'))
        finally: h.close()
    def test_claim_through_tool(self):
        h = Harness({'deal': False})
        try:
            h.gate('a1'); self.assertTrue(h.tool('a1', {'cmd': 'claim', 'game': 't1'}).get('ok'))
            self.assertIn('one write lease at a time', h.tool('a1', {'cmd': 'claim', 'game': 't2'})['error'])
            self.assertTrue(any(e['via'] == 'claim' for e in h.events('lease_take')))
        finally: h.close()
    def test_netd_lease_nx(self):
        h = Harness({'deal': False}, mode='nx')
        try:
            h.gate('a1'); h.gate('a2')
            self.assertIn('free now', h.tool('a2', {'cmd': 'submit', 'game': 't1', 'code': '# SPEED=2'})['error'])
            self.assertTrue(h.net('a1', 'take', sub='t1').startswith('ok: you write t1')); self.assertEqual(gwy.sub_get('t1')['holder'], 'a1')
            self.assertIn('Your code was not timed', h.tool('a2', {'cmd': 'submit', 'game': 't1', 'code': '# SPEED=2'})['error'])
            self.assertTrue(h.tool('a1', {'cmd': 'submit', 'game': 't1', 'code': '# SPEED=2'})['correct'])
            self.assertEqual(sum(1 for x in h.gw.log if x[1] == 'submit'), 1)   # the refused one was never timed
            h.tick(1300); leases.tick(core.now()); self.assertIsNone(gwy.sub_get('t1')['holder'])
        finally: h.close()
    def test_pilot_idle(self):
        h = Harness({'deal': False}, mode='pilot')
        try:
            h.gate('a1'); h.net('a1', 'take', sub='t1'); self.assertEqual(leases.writer(gwy.sub_get('t1'), core.now()), 'a1')
            h.tick(901); self.assertIsNone(leases.writer(gwy.sub_get('t1'), core.now()))
        finally: h.close()

if __name__ == '__main__': unittest.main()
