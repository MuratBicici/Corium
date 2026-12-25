"""Where the modules' pieces sit on the bar once the user has moved one.

As long as nothing was moved the modules' manifests say it: a capsule and an order. The first move writes down the whole left and
right capsule as two lists of keys, {"left": [...], "right": [...]}, and from then on the lists count. A key whose module does not
run keeps its place in them; a piece the lists do not know goes where its manifest puts it among the others. The middle is fixed.
"""

from collections.abc import Iterable

from iumkit.manifest import CAPSULES

SIDES = ("left", "right")


def cleaned(moved) -> dict[str, list[str]]:
    """What the settings hold, or {} when nothing was moved. Every key once, whatever the file says."""
    if not isinstance(moved, dict):
        return {}
    seen: set[str] = set()
    out: dict[str, list[str]] = {}
    for side in SIDES:
        keys = moved.get(side)
        out[side] = [k for k in keys if isinstance(k, str) and not (k in seen or seen.add(k))] if isinstance(keys, list) else []
    return out if seen else {}


def natural(pieces: Iterable) -> list:
    """Low order first, then by key, so the place never depends on which module started first."""
    return sorted(pieces, key=lambda p: (p.order, p.key))


def lists(pieces: Iterable, moved) -> dict[str, list[str]]:
    """The two sides in full: the pieces that are here and the ones that keep their place while they are away."""
    out = cleaned(moved) or {side: [] for side in SIDES}
    known = {key for keys in out.values() for key in keys}
    here = {p.key: p for p in pieces}
    for piece in natural(here.values()):
        if piece.key in known or piece.capsule not in SIDES:
            continue
        side = out[piece.capsule]
        # Before the first one that comes after it by the manifests; one that was brought here from the other side says nothing
        later = (i for i, key in enumerate(side) if key in here and here[key].capsule == piece.capsule
                 and (here[key].order, key) > (piece.order, piece.key))
        side.insert(next(later, len(side)), piece.key)
    return out


def arrange(pieces: Iterable, moved=None) -> dict[str, list]:
    """The pieces of every capsule in their order."""
    here = {p.key: p for p in pieces}
    middle = natural(p for p in here.values() if p.capsule not in SIDES)
    fixed = {p.key for p in middle}
    out: dict[str, list] = {capsule: [] for capsule in CAPSULES}
    for side, keys in lists(here.values(), moved).items():
        out[side] = [here[key] for key in keys if key in here and key not in fixed]
    for piece in middle:
        out[piece.capsule].append(piece)
    return out


def move(pieces: Iterable, moved, key: str, side: str, before: str = "", after: str = "") -> dict[str, list[str]]:
    """The lists after the piece went to that side, in front of the piece `before`, or right behind `after` when it is the last one.
    {} when everything is where the manifests put it again."""
    pieces = list(pieces)
    out = lists(pieces, moved)
    for keys in out.values():
        if key in keys:
            keys.remove(key)
    keys = out[side]
    keys.insert(keys.index(before) if before in keys else keys.index(after) + 1 if after in keys else len(keys), key)
    return {} if out == lists(pieces, None) else out
