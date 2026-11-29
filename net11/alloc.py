"""Allocation by marginal value (config alloc='marginal', net12; research/agent-net-2026-11-13/net12-spec.md 1). The value of an item is
v = share x value_task x p:
  value_task  a sub-goal's remaining value by the task interface (gwy.sub_value); an ask's value (asks.value: V(sub) x its shares)
  share       1 for every item the task gives (sub-goals with their own value): the plan never overrides the task's weights (coordinator,
              2026-11-19). For a part the plan created (one big goal) the part's plan share is the ask's own share, inside asks.value (value
              conservation, as the parts of a split), and the factor here is the needs boost 1 + 0.5 x (not-done blocks whose `needs` name its
              block) -- the same v as share x value_task with the shares normalised to a mean of 1, up to one common factor
  p           effort.p: 1 while the counted effort since the item's last progress is <= T, else T / E (floor 0.1); untried items 1
Read by the dealer (weights; still among the items dealt to the fewest others), NEXT ITEM offers and the SUB-GOALS rows (v= and why)."""
from . import core, gateway as gwy


def init(): pass
def on(): return core.C.get('alloc') == 'marginal'
def ekey(kind, key): return key if kind == 'sub' else f'#{key}'   # the effort key of an item ('#<id>' for an ask)
def share(kind, key, obj):
    from . import plan
    return plan.boost(kind, key, obj) if core.on('plan') else 1.0
def value(kind, key, obj, sg, now):   # (LOCK)
    from . import asks, effort
    vt = gwy.sub_value(obj) if kind == 'sub' else asks.value(obj, sg)
    return share(kind, key, obj) * vt * effort.p(ekey(kind, key), now)
def why(kind, key, obj, now):   # (LOCK) the short reason of v (SUB-GOALS rows, offers)
    from . import effort
    k = ekey(kind, key); sh = share(kind, key, obj)
    if effort.untried(k, now): s = 'untried'
    else:
        e, pp = effort.E(k, now), effort.p(k, now)
        s = (f"p {pp:.2f}: " if pp < 1 else '') + f"{e / 60:.0f} writer-min since its last progress"
    return s + (f"; needed x{sh:.1f}" if sh != 1 else '')
