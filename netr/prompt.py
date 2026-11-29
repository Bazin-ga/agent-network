"""The agents' texts follow the switches (core.C, ablations): a mechanism that does not run is not described. From the one source of each text
(prompt.md, reflect.md, pivot.md, view.HELP) render(name, text, off) cuts what belongs to the mechanisms in `off`: whole numbered items,
lines, or short spans; with every switch on nothing is cut. `python3 -I netr/prompt.py <suffix> <switch>=0 ...` writes
netr/{prompt,reflect,pivot}-<suffix>.md for an ablation run."""
import os, sys

SW = ('semantic', 'board', 'plan', 'seat', 'effort', 'dormancy')
def off_set(c):   # the mechanisms that do not run under constants c (core.on's rule: plan, seat and effort need the board)
    off = {k for k in SW if not c.get(k, 1)}; return off | ({'plan', 'seat', 'effort'} if 'board' in off else set())
CUTS = [   # (text, must be off, must be on, op, args): op 'items' (numbers), 'lines' (prefixes), 'cut' (old, new); applied in this order
    ('prompt', {'dormancy'}, (), 'cut', (' All agents start together;\nagents go dormant while there is less useful work than agents online.', '')),
    ('prompt', {'board'}, (), 'cut', (' An ask that is wrong or not needed: `--refutes <id>`\n   with your reason as the summary.', '')),
    ('prompt', {'seat'}, (), 'cut', (', a note or an answer', ' or an answer')), ('prompt', {'board', 'seat'}, (), 'cut', (' or an answer', '')),
    ('prompt', {'plan'}, {'board'}, 'cut', (' a part of the opening plan,', '')), ('prompt', {'seat'}, {'board'}, 'cut', (' an item the planner seat made,', '')),
    ('prompt', {'plan', 'seat'}, {'board'}, 'cut', ('Every part of the opening plan and every item the planner seat made is', 'Every item there is')),
    ('prompt', {'plan'}, {'board', 'seat'}, 'cut', ('part of the opening plan and every ', '')), ('prompt', {'seat'}, {'board', 'plan'}, 'cut', (' and every item the planner seat made', '')),
    ('prompt', {'semantic'}, {'board'}, 'cut', ('read the closest findings, build on them, ', '')),
    ('prompt', {'board'}, (), 'cut', ('; meanwhile it closes nothing and is not offered as a lead', '')),
    ('prompt', {'board'}, (), 'cut', ('Start where the network deals you. Others see what you see, so the most obvious work draws everyone: start from the item `net view` gives\n'
                                      '   you (STARTING POINT, NEXT ITEM), unless you have a clear reason not to. ', '')),   # `net doing` stays (semantic neighbourhood)
    ('prompt', {'board'}, (), 'items', (5,)), ('prompt', {'effort'}, (), 'items', (7,)), ('prompt', {'plan'}, (), 'items', (8,)), ('prompt', {'seat'}, (), 'items', (9,)),
    ('prompt', {'board'}, (), 'cut', (' an answer,', '')), ('prompt', {'seat'}, (), 'cut', (' a mark on your item,', '')), ('prompt', {'board'}, (), 'cut', (', a request naming you', '')),
    ('prompt', {'dormancy'}, (), 'items', (11,)), ('prompt', {'board'}, (), 'cut', (' item files,', '')),
    ('prompt', {'board'}, (), 'cut', ("see the task's tips.", "see the task's tips.\n     If you write comparison tests (your build against the reference), put them in the public area "
                                      "so that others can use them.")),   # item 5's sentence on sharing tests: kept, in the public area's paragraph
    ('reflect', {'board'}, (), 'cut', ('it answers an item, add\n   `--resolves <id>`; if ', '')), ('reflect', {'board'}, (), 'items', (3, 4)),
    ('reflect', {'board', 'dormancy'}, (), 'items', (6,)),
    ('reflect', {'board'}, {'dormancy'}, 'cut', ('the view offers you a NEXT ITEM, start from it unless you have a clear reason not to; if ', '')),
    ('reflect', {'dormancy'}, {'board'}, 'cut', ('; if it shows DORMANCY SUGGESTED, decide whether\n   to go dormant (protocol 11)', '')),
    ('pivot', {'effort'}, (), 'cut', (' (stalled ones)', '')), ('pivot', {'effort'}, (), 'cut', ('try a stalled sub-goal', 'try a sub-goal')),
    ('pivot', {'board'}, (), 'cut', (' and the items offered to you', '')), ('pivot', {'board'}, (), 'cut', ('take an offered item (`net take <id>`), ', '')),
    ('pivot', {'board'}, (), 'cut', ('ask for help with the materials attached (`net ask "<task>" --done "<deliverable + check>" --attach FILE`), ', '')),
    ('pivot', {'dormancy'}, (), 'cut', (', then\nNETWORK SIZE', '')), ('pivot', {'dormancy'}, {'board'}, 'cut', ('idea, ask for help', 'idea, or ask for help')),
    ('pivot', {'dormancy', 'board'}, (), 'cut', ('know, try a', 'know, or try a')),
    ('pivot', {'dormancy'}, (), 'cut', (', or, if\nyou see nothing worth doing (especially when the view suggests dormancy), go dormant: give back what you hold with a handoff '
                                      'note, run\n`net sleep`, and end your turn.', '.')),
    ('help', {'board'}, (), 'cut', ('what you hold, items for you, ', '')), ('help', {'dormancy'}, (), 'cut', (', network size', '')), ('help', {'semantic'}, (), 'cut', (', neighbours', '')),
    ('help', {'board'}, (), 'cut', (' [--resolves <ids>]', '')), ('help', {'board'}, (), 'cut', ('posts and items', 'posts')),
    ('help', {'board'}, (), 'lines', ('  net claim ', '  net take ', '  net release ', '  net ask ', '  net close ', '  net file ')), ('help', {'effort'}, (), 'lines', ('  net keep ',)),
    ('help', {'plan'}, (), 'lines', ('  net plan ',)), ('help', {'dormancy'}, (), 'lines', ('  net sleep ',)), ('help', {'seat'}, (), 'lines', ('planner seat ', '  net ledger ', '  net report '))]


def render(name, text, off):
    for n, need_off, need_on, op, args in CUTS:
        if n != name or not set(need_off) <= off or set(need_on) & off: continue
        if op == 'cut':
            if args[0] not in text: raise ValueError(f'{name}: {args[0][:60]!r} not found (the source changed?)')
            text = text.replace(args[0], args[1], 1); continue
        lines, out, skip = text.split('\n'), [], False
        for l in lines:
            num = l.split('.', 1)[0] if l[:1].isdigit() else None
            if num is not None and num.isdigit(): skip = int(num) in args
            elif not l.startswith(' '): skip = False   # an unindented line ends an item
            if not ((op == 'items' and skip) or (op == 'lines' and l.startswith(args))): out.append(l)
        if len(out) == len(lines): raise ValueError(f'{name}: nothing to cut for {args} (the source changed?)')
        text = '\n'.join(out)
    return text


if __name__ == '__main__':   # write the texts of an ablation: netr/<name>-<suffix>.md
    d = os.path.dirname(os.path.abspath(__file__)); suffix = sys.argv[1]; off = off_set({k: int(v) for k, v in (a.split('=') for a in sys.argv[2:])})
    for name in ('prompt', 'reflect', 'pivot'):
        open(f'{d}/{name}-{suffix}.md', 'w').write(render(name, open(f'{d}/{name}.md').read(), off))
    print(f'netr/*-{suffix}.md written; off: {", ".join(sorted(off))}')
