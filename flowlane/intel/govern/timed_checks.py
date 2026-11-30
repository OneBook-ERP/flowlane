"""Checks of a case whose steps happen over months (E3 status moves): each step is judged by the pack in force when it
happened, not by the pack in force when the case's anchor was created (R53).

A deal created under v1 and moved after v2 was signed is checked against v2 for those moves; a deal created before the
first signature is governed from its first step after it (its creation and earlier steps are noted, not checked). A step
the status log cannot vouch for (an entry without a log, a status renamed since) carries a note instead (R54).
"""

from dataclasses import replace

from flowlane.intel.govern.cases import pack_in_force


def check_timed(case, ctx, snapshot: dict, system: set | None, snap_of) -> tuple[list, list]:
	"""(path exceptions, role exceptions) of an E3 case; `snap_of(pack)` returns a pack's frozen snapshot."""
	from flowlane.intel.govern.checks import _cached, _note

	clock = lambda ts: _cached(f"pack:{case.cycle}:{case.company}:{ts}", lambda: pack_in_force(case.cycle, case.company, ts))  # noqa: E731
	paths, before = _paths(ctx, case, clock, snap_of)
	roles, early = _roles(ctx, snapshot, system, clock, snap_of)
	if before or early:
		_note(ctx, "steps before the first signed pack are not checked")
	return paths, roles


def _paths(ctx, case, clock, snap_of) -> tuple[list, int]:
	from flowlane.intel.govern.checks import _note, check_paths

	out, before = [], 0
	for item, (ts, note) in zip(ctx.used, ctx.timed, strict=True):
		if note:
			_note(ctx, note)
			continue
		pack = clock(ts) if ts else case.pack
		if not pack:
			before += 1
			continue
		for exc in check_paths(replace(ctx, used=[item]), snap_of(pack)):
			exc.update(ts=ts, pack=pack)
			out.append(exc)
	return out, before


def _roles(ctx, snapshot: dict, system, clock, snap_of) -> tuple[list, int]:
	"""Created / submitted events under the pack at the anchor's creation; each logged move under the pack at the move."""
	from flowlane.intel.govern.checks import check_roles

	created = clock(ctx.anchored) if ctx.anchored else None
	out = check_roles(replace(ctx, moves=[]), snapshot, system) if created else []
	by_pack: dict = {}
	early = 0
	for move in ctx.moves:
		pack = clock(move[4]) if move[4] else None
		if pack:
			by_pack.setdefault(pack, []).append(move)
		else:
			early += 1
	for pack, moves in sorted(by_pack.items()):
		for exc in check_roles(replace(ctx, docs=[], moves=moves), snap_of(pack), system):
			exc["pack"] = pack
			out.append(exc)
	return out, early + (0 if created else 1)
