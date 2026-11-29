"""staffing: the opening releases max(3, useful) and holds the rest; dealt starting points taken as write leases (different items for agents
released together); useful slots; DORMANCY SUGGESTED to the excess; sleep always accepted (ends the lease); waking when useful slots appear;
stalls after 3 writers without progress; 'staff' events."""
import unittest
from harness import Harness
from net11 import core, staffing, gateway as gwy, leases

class T(unittest.TestCase):
    def test_opening_deal(self):
        h = Harness({'readers': False}, count=6)
        try:
            ok = [h.gate(f'a{i}') for i in range(6)]
            self.assertEqual(ok, [True, True, True, False, False, False])   # useful = 3 free items (no reader slots without readers)
            gwy.refresh(); writers = sorted(leases.writer(g, core.now()) for g in gwy.subgoals())
            self.assertEqual(writers, ['a0', 'a1', 'a2']); self.assertEqual(len([e for e in h.events('lease_take') if e['via'] == 'deal']), 3)
            self.assertIn('STARTING POINT: you write', h.net('a0', 'view'))
            self.assertIn('Your lease on', h.net('a0', 'sleep', note='stop here'))
            self.assertTrue(h.gate('a3'))   # a free item again: the first held agent is released
        finally: h.close()
    def test_dormancy_and_wake(self):
        h = Harness({'readers': False, 'deal': False}, tasks=('t1',), count=4)
        try:
            for a in ('a1', 'a2', 'a3'): h.gate(a)
            h.net('a1', 'take', sub='t1'); v = h.net('a2', 'view'); self.assertIn('DORMANCY SUGGESTED', v)
            h.net('a2', 'sleep'); self.assertFalse(h.gate('a2'))   # 1 useful slot (a1 writes t1) for 2 online
            h.tick(1); h.net('a1', 'release', sub='t1', note='n'); h.tick(1); h.net('a3', 'sleep'); h.tick(1); h.net('a1', 'sleep')
            self.assertTrue(h.gate('a2'))   # the free item is a useful slot: the first sleeper is woken
        finally: h.close()
    def test_stall(self):
        h = Harness({'deal': False}, tasks=('t1', 't2'))
        try:
            sg = [{'item': 't1', 'progress': 0, 'holder': None, 'state': 'OPEN'}]
            for i in range(3):
                sg[0]['holder'] = f'a{i}'; staffing.track(sg, core.now()); sg[0]['holder'] = None; staffing.track(sg, core.now())
            self.assertTrue(staffing.stalled('t1')); self.assertEqual(len(h.events('stint')), 3)
            h.t[0] += 61; staffing.staff_event(gwy.subgoals(), core.now()); self.assertTrue(h.events('staff'))
        finally: h.close()

if __name__ == '__main__': unittest.main()
