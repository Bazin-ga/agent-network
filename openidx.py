"""openidx (net10o2, 2026-11-16) — who READ, RAN, COPIED or WROTE which PUBLIC-AREA path, from the agents' session transcripts.
The netd cannot see file reads: they happen inside the sandboxes. Claude Code records every tool call in the agent's transcript
(RUN/agents/<agent>/.claude-home/projects/**/*.jsonl), which lies outside the sandbox. Index scans the lines added since its last
scan (offsets per file; only complete lines) and attributes each tool call that names a public-area path:
  Read / NotebookRead (file_path) -> read; Write / Edit / MultiEdit / NotebookEdit (file_path) -> write; Grep (path) -> read;
  Glob (path) -> list; Bash (the command text, heredocs included), per path:
    write  the target of > / >> / tee, the destination of cp / mv / rsync / install, mkdir / touch
    copy   a source of cp / rsync / install / shutil.copy*
    run    after python / python3 / bash / sh (or .../python), or a directory put on sys.path / PYTHONPATH
    list   a directory given to ls / find / tree / du / stat
    read   anything else (cat, head, grep, a path inside a python heredoc, ...)
  Relative names after `cd /run/coral/open/shared/<dir>` in the same command are resolved against that directory.
A directory that was read / run / copied counts for every path below it (grep -r, cp -r, a script walking it). Paths built at
run time inside a program (variables, globs) are invisible here; such reads are not attributed.
The same rules as open_report.py (2026-11-16) for the public area; nothing task-specific."""
import glob, json, os, re, shlex, datetime as dt
SHARED = '/run/coral/open/shared'
END = r"[^\s'\"`;|&<>(){}\[\],]*"
PATH_RE = re.compile(re.escape(SHARED) + END)
CD_RE = re.compile(r'(?:^|[;&|\n]\s*)cd\s+(' + re.escape(SHARED) + END + ')')
REL_RE = re.compile(r"(?<![\w./-])([\w][\w./-]*\.(?:py|sh|json|jsonl|txt|md|npy|npz|csv|pkl|log))(?![\w./-])")   # a file name or a sub/path
LIST_CMDS = ('ls', 'find', 'tree', 'du', 'stat')

def clean(p):
    p = p.rstrip('.:,;)') or p
    p = os.path.normpath(p)
    return p if (p == SHARED or p.startswith(SHARED + '/')) and '/..' not in p else None

def bash_acts(cmd, path):
    acts = set()
    for sg in re.split(r'(?:&&|\|\||;|\n|\|)', cmd):
        if path not in sg: continue
        s = sg.strip()
        try: tok = shlex.split(s, posix=True)
        except ValueError: tok = s.split()
        if not tok: continue
        while tok and re.match(r'^\w+=', tok[0]): tok = tok[1:]   # VAR=value prefixes
        if not tok: continue
        w = os.path.basename(tok[0])
        if w in ('timeout', 'nice', 'env') and len(tok) > 1: tok = tok[1:]; w = os.path.basename(tok[0])
        if w == 'cd': acts.add('cd'); continue   # changing into a folder uses nothing in it
        if w in ('cp', 'rsync', 'mv', 'install'):
            files = [x for x in tok[1:] if not x.startswith('-')]
            if files and path in files[-1] and len(files) > 1: acts.add('write')
            if any(path in x for x in files[:-1]): acts.add('copy')
        elif re.search(r'(>>?|\btee\b(?:\s+-a)?)\s*' + re.escape(path), s) or w in ('mkdir', 'touch'): acts.add('write')
        elif re.match(r'^(python[\d.]*|bash|sh)$', w):
            arg = next((x for x in tok[1:] if not x.startswith('-')), '')
            acts.add('run' if path in arg and arg.endswith(('.py', '.sh')) else 'read')
        elif w in LIST_CMDS: acts.add('list')
        if re.search(r'(sys\.path\.(insert|append)\([^)]*|PYTHONPATH=)' + re.escape(path), s): acts.add('run')
        if re.search(r'shutil\.copy\w*\(\s*[\'"]' + re.escape(path), s): acts.add('copy')
    return acts or {'read'}

def touches(tool, inp):
    """-> [(public path, act)] for one tool call (tool name, input dict)."""
    out = []
    if tool in ('Read', 'NotebookRead', 'Write', 'Edit', 'MultiEdit', 'NotebookEdit'):
        p = clean(str(inp.get('file_path') or inp.get('notebook_path') or ''))
        if p: out.append((p, 'read' if tool in ('Read', 'NotebookRead') else 'write'))
    elif tool in ('Grep', 'Glob'):
        p = clean(str(inp.get('path') or ''))
        if p: out.append((p, 'read' if tool == 'Grep' else 'list'))
    elif tool == 'Bash':
        cmd = str(inp.get('command') or '')
        if SHARED not in cmd: return out
        seen = set()
        for m in PATH_RE.finditer(cmd):
            raw = m.group(0); p = clean(raw)
            if not p or p in seen: continue
            seen.add(p)
            for a in bash_acts(cmd, raw):
                if a != 'cd': out.append((p, a))
        for m in CD_RE.finditer(cmd):   # relative file names after `cd <public dir>` in the same command
            d = clean(m.group(1))
            if not d: continue
            rest = cmd[m.end():]
            for r in REL_RE.finditer(rest):
                p = clean(d + '/' + r.group(1))
                if p and p not in seen:
                    seen.add(p)
                    for a in bash_acts(rest, r.group(1)):
                        if a != 'cd': out.append((p, a))
    return out

def ts(s):
    try: return dt.datetime.fromisoformat(str(s).replace('Z', '+00:00')).timestamp()
    except Exception: return None

class Index:
    """Incremental index over one run's transcripts: path -> agent -> {read, run, copy, write, list, first, last}."""
    def __init__(self, run_dir):
        self.run = run_dir; self.off = {}; self.paths = {}
    def files(self):
        return glob.glob(os.path.join(self.run, 'agents', '*', '.claude-home', 'projects', '**', '*.jsonl'), recursive=True) if self.run else []
    def scan(self):
        """Read the lines added since the last scan; returns the new events [(agent, t, path, act)]."""
        new = []
        for f in self.files():
            try: size = os.path.getsize(f)
            except OSError: continue
            pos = self.off.get(f, 0)
            if size <= pos: continue
            agent = f.split('/agents/', 1)[1].split('/', 1)[0]
            with open(f, 'rb') as fh:
                fh.seek(pos); data = fh.read(size - pos)
            end = data.rfind(b'\n')
            if end < 0: continue
            self.off[f] = pos + end + 1
            for line in data[:end].split(b'\n'):
                if SHARED.encode() not in line: continue
                try: d = json.loads(line)
                except Exception: continue
                if d.get('type') != 'assistant': continue
                t = ts(d.get('timestamp')) or 0
                for b in (d.get('message') or {}).get('content') or []:
                    if isinstance(b, dict) and b.get('type') == 'tool_use':
                        for p, a in touches(b.get('name'), b.get('input') or {}):
                            e = self.paths.setdefault(p, {}).setdefault(agent, {'first': t, 'last': t})
                            e[a] = e.get(a, 0) + 1; e['last'] = max(e['last'], t); e['first'] = min(e['first'], t)
                            new.append((agent, t, p, a))
        return new
    def users(self, linked, acts=('read', 'run', 'copy')):
        """agent -> sorted acts, for the agents that used a linked path: the path itself, anything below it (a linked folder), or a
        folder above it that was read / run / copied as a whole."""
        out = {}
        for p, ags in self.paths.items():
            if not (p == linked or p.startswith(linked + '/') or linked.startswith(p + '/')): continue
            for ag, e in ags.items():
                got = [a for a in acts if e.get(a)]
                if p != linked and not p.startswith(linked + '/'): got = [a for a in got if a in ('read', 'copy', 'run')]   # a folder above
                if got: out.setdefault(ag, set()).update(got)
        return {k: sorted(v) for k, v in out.items()}
