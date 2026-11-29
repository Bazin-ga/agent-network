"""lookfirst (net11g, research/agent-net-2026-11-13/arcdiag-prep.md): with the key on, the lines that give an agent an item -- STARTING
POINT (the dealt start), NEXT ITEM (an offer in a view or a reply) and READER WORK -- end with a pointer to `net doing "<item>: ..."`, and
`net help` starts with the look-first block (the netd's help reply carries it between markers; the CLI prints it before its own help);
with it off (every configuration but net11g) those lines carry no pointer and the CLI prints exactly its old help. net11g = net11f + lookfirst."""
import http.server, json, os, subprocess, sys, threading, unittest
from harness import Harness
from net11 import core, config, gateway as gwy, leases, staffing
CLI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bin', 'net11')


def cli_help(reply):   # the CLI's `net help` against a fake netd answering `reply` to 'help' (None: no netd configured)
    env = {'PATH': '/usr/bin:/bin'}
    srv = None
    if reply is not None:
        class Hd(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                self.rfile.read(int(self.headers.get('Content-Length') or 0)); b = json.dumps({'text': reply}).encode()
                self.send_response(200); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Hd); threading.Thread(target=srv.serve_forever, daemon=True).start()
        env.update(NET_URL=f'http://127.0.0.1:{srv.server_address[1]}', NET_AGENT='a1', NET_TOKEN='t')
    try: return subprocess.run([sys.executable, '-I', CLI, 'help'], capture_output=True, text=True, env=env, timeout=30).stdout
    finally:
        if srv: srv.shutdown()

HINT = 'Before your first move on it: `net doing "'


class T(unittest.TestCase):
    def test_config(self):
        f, g = config.build('net11f'), config.build('net11g')
        self.assertEqual({k for k in f if f[k] != g[k]}, {'lookfirst', 'name'}); self.assertTrue(g['lookfirst'])
        self.assertFalse(any(config.build(n)['lookfirst'] for n in config.CONFIGS if n not in ("net11g", "net11gnd", "net12")))   # net12 = net11g + ... (2026-11-19)
        self.assertTrue(config.build('net11f', ['lookfirst=true'])['lookfirst'])

    def test_starting_point_and_next_item(self):
        for on in (False, True):
            h = Harness({'lookfirst': on}, tasks=('t1', 't2', 't3'), count=3)
            try:
                self.assertTrue(h.gate('a1')); k = leases.sub_of('a1', gwy.subgoals(), core.now()); self.assertTrue(k)
                v = h.net('a1', 'view'); sp = next(l for l in v.split('\n') if l.startswith('STARTING POINT'))
                self.assertEqual(HINT in sp, on, sp)
                if on: self.assertTrue(sp.endswith(f'`net doing "{k}: <what you will try>"` shows what the network already knows from similar items (findings, tools, who works on them).'))
                h.tick(1); r = h.net('a1', 'release', sub=k, note='n')
                nx = next(l for l in r.split('\n') if l.startswith('NEXT ITEM'))
                self.assertEqual(HINT in nx, on, nx); self.assertNotIn(f'NEXT ITEM: {k} ', nx)
                h.tick(1); v2 = h.net('a1', 'view'); nv = [l for l in v2.split('\n') if l.startswith('NEXT ITEM')]
                self.assertTrue(nv); self.assertEqual(HINT in nv[0], on)
            finally: h.close()

    def test_reader_work(self):
        for on in (False, True):
            h = Harness({'lookfirst': on}, tasks=('t1',), count=2)
            try:
                self.assertTrue(h.gate('a1')); self.assertTrue(h.gate('a2'))
                v = h.net('a2', 'view'); rl = [l for l in v.split('\n') if 'no item is free for you' in l or l.startswith('READER WORK')]
                self.assertTrue(rl, v); self.assertEqual(HINT in rl[0], on, rl[0])
                if on: self.assertIn('net doing "t1: <what you will try>"', rl[0])
            finally: h.close()


    def test_help(self):
        for on in (False, True):
            h = Harness({'lookfirst': on}, tasks=('t1',), count=2)
            try:
                r = h.net('a1', 'help')
                if on: self.assertTrue(r.startswith('<<top>>\n') and '<</top>>\n' in r and 'net search' in r, r)
                else: self.assertEqual(r, '')
            finally: h.close()
        base = cli_help(None)                                  # no netd: the CLI's own help
        self.assertTrue(base.startswith('net commands'))
        self.assertEqual(cli_help(''), base)                   # a netd without lookfirst: the same bytes
        self.assertEqual(cli_help('islands (x)'), base[:-1] + '\nislands (x)\n')   # islands lines appended at the end, as before
        top = cli_help(staffing.LOOK_HELP)                     # lookfirst: the block first, then the CLI's help, unchanged
        self.assertTrue(top.startswith('look first')); self.assertTrue(top.endswith(base)); self.assertNotIn('<<top>>', top)
        self.assertIn('net search', '\n'.join(top.split('\n')[:8]))


if __name__ == '__main__': unittest.main()
