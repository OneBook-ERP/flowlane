"""Frappe CRM demo history (LEAD, DEAL): planted lead and deal walks plus their ground truth.

Called from `generate.run` for the LEAD and DEAL cycles (needs the crm app). Same conventions as the other generators:
builders in chains_crm, back-dated documents and status logs, Created / Submitted Intel Events at the planted times, one
idempotence marker per company, truth computed from what was actually created.

Users: Sana (Sales lane) owns Trading's leads and deals, Rhea (Sales lane, default company Demo Retail Co) owns
Retail's, so the owner rule (roadmap §4.7.4) puts each case in its company. Mohan (Manufacturing lane) makes Trading's planted
stage moves. Won deals hand a submitted Quotation to O2C for about 60 %; no Sales Order follows (O2C numbers unchanged).
"""

import random
from datetime import timedelta

import frappe
from frappe.utils import add_days, getdate, today

from flowlane.intel.demo import chains_crm as cc
from flowlane.intel.demo.generate import Ctx, _commit, _quota

MARKER = "flowlane_intel_demo_crm_{}"
LADDER = ["Qualification", "Demo/Making", "Proposal/Quotation", "Negotiation", "Ready to Close", "Won"]
LOST_REASONS = ["Pricing", "Competition", "Budget Constraints", "No Decision-Maker"]

# Lead kinds: standard (New > Contacted > Qualified > deal), nurture (... > Nurture > Qualified > deal), early (Contacted >
# deal, CRM then marks it Qualified unlogged), junk (New > Junk), unqualified (New > Contacted > Unqualified), open.
# Deal kinds: won (full ladder), fast (fast-track: Qualification > Proposal, Negotiation > Won), jump (Qualification or
# Demo/Making > Won: Path), lost (some stage > Lost), reopen (> Lost > Qualification > ...: Path where not designed), open.
TRADING_CRM = {
	"leads": {"standard": 32, "nurture": 8, "early": 0, "junk": 6, "unqualified": 14, "open": 20},
	"deals": {"won": 17, "fast": 4, "jump": 4, "lost": 15, "reopen": 0, "open": 10},
	"direct": 10,
	"foreign_moves": 3,
	"quote_share": 0.6,
	"owner": "Sana",
}
RETAIL_CRM = {
	"leads": {"standard": 26, "nurture": 6, "early": 4, "junk": 8, "unqualified": 14, "open": 22},
	"deals": {"won": 23, "fast": 0, "jump": 0, "lost": 15, "reopen": 2, "open": 10},
	"direct": 14,
	"foreign_moves": 0,
	"quote_share": 0.6,
	"owner": "Rhea",
}
TRADING_LEAD_VARIANTS = ["Standard qualification", "Nurture", "Disqualify", "Convert before qualifying"]
RETAIL_LEAD_VARIANTS = ["Standard qualification", "Nurture", "Disqualify"]  # early conversions are Path exceptions here
TRADING_DEAL_VARIANTS = ["Standard pipeline", "Direct deal", "Lost with reason", "Deal fast-track"]
RETAIL_DEAL_VARIANTS = ["Standard pipeline", "Direct deal", "Lost with reason"]  # re-opens are Path exceptions here


def scaled(profile: dict, scale: float) -> dict:
	"""The profile with every planted count multiplied (small test runs); at least one of each planted kind."""
	if scale == 1:
		return profile
	size = lambda n: max(1, round(n * scale)) if n else 0  # noqa: E731
	out = dict(profile)
	for key in ("leads", "deals"):
		out[key] = {k: size(v) for k, v in profile[key].items()}
	out["direct"] = size(profile["direct"])
	out["foreign_moves"] = min(size(profile["foreign_moves"]), out["deals"]["won"] + out["deals"]["lost"] + out["deals"]["open"])
	total = sum(1 for k in ("standard", "nurture", "early") for _ in range(out["leads"][k])) + out["direct"]
	out["deals"] = _fit(out["deals"], total)
	return out


def _fit(kinds: dict, total: int) -> dict:
	"""Trim or pad the open deals so the deal kinds add up to the deal sources."""
	out = dict(kinds)
	out["open"] = max(0, out["open"] + total - sum(out.values()))
	while sum(out.values()) > total:
		k = max(out, key=out.get)
		out[k] -= 1
	return out


def ensure_crm_users(users: dict) -> None:
	"""Rhea's lane row belongs to Demo Retail Co, and so does her default company (the CRM owner rule reads it)."""
	rhea = users["Rhea"]
	frappe.db.set_value("Intel User Lane", {"user": rhea, "lane": "Sales"}, "company", "Demo Retail Co")
	if frappe.defaults.get_user_default("company", rhea) != "Demo Retail Co":
		frappe.defaults.set_user_default("company", "Demo Retail Co", rhea)


def crm_truth(company, profile, seed, users, start, commit, existing) -> dict:
	key = MARKER.format(frappe.scrub(company))
	done = frappe.db.get_default(key)
	if done == str(seed) and existing:
		return existing
	if done:
		frappe.throw(f"{company} already has CRM demo data (seed {done}) without matching ground truth; call reset() first")
	cc.ensure_crm_masters()
	_commit(commit)
	rng = random.Random(f"{seed}:crm:{company}")
	run = _Run(Ctx(company, users, rng), company, profile, start)
	leads = [run.lead(i, kind) for i, kind in enumerate(_quota(rng, sum(profile["leads"].values()), profile["leads"]))]
	_commit(commit)
	sources = [r for r in leads if r.get("convert_at")] + [None] * profile["direct"]
	rng.shuffle(sources)
	kinds = _quota(rng, len(sources), profile["deals"])
	foreign = set(rng.sample([i for i, k in enumerate(kinds) if k in ("won", "lost", "open")], profile["foreign_moves"]))
	deals = [run.deal(lead, kind, i in foreign) for i, (lead, kind) in enumerate(zip(sources, kinds, strict=True))]
	_commit(commit)
	frappe.db.set_default(key, str(seed))
	_commit(commit)
	return _summary(company, leads, deals, run.ctx.events, profile)


class _Run:
	"""One company's generation: lead and deal walks on planted days."""

	def __init__(self, ctx: Ctx, company: str, profile: dict, start):
		self.ctx, self.company, self.profile = ctx, company, profile
		self.rng = ctx.rng
		self.owner = profile["owner"]
		self.abbr = frappe.get_cached_value("Company", company, "abbr")
		self.first = add_days(getdate(start), 3)
		self.last = add_days(getdate(today()), -45)  # room for the walk after the last creation

	def user(self, who: str) -> str:
		return self.ctx.users[who]

	def day0(self):
		return add_days(self.first, self.rng.randrange((getdate(self.last) - getdate(self.first)).days))

	def later(self, ts, median_days: float):
		hours = max(4, self.rng.gauss(median_days * 24, median_days * 8))
		return ts + timedelta(hours=hours)

	def walk(self, statuses: list, ts, movers: dict | None = None) -> list:
		"""[(status, entered, by)]; `movers` = {index: first name} for moves not made by the owner."""
		out = [(statuses[0], ts, self.user(self.owner))]
		for i, st in enumerate(statuses[1:]):
			ts = self.later(ts, 3)
			out.append((st, ts, self.user((movers or {}).get(i + 1, self.owner))))
		return out

	# ------------------------------------------------------------ leads

	def lead(self, seq: int, kind: str) -> dict:
		path = {
			"standard": ["New", "Contacted", "Qualified"],
			"nurture": ["New", "Contacted", "Nurture", "Qualified"],
			"early": ["New", "Contacted"],
			"junk": ["New", "Junk"],
			"unqualified": ["New", "Contacted", "Unqualified"],
			"open": ["New", "Contacted"][: 1 + self.rng.randrange(2)],
		}[kind]
		created = self.ctx.ts(self.day0())
		walk = self.walk(path, created)
		lost = self.rng.choice(LOST_REASONS) if path[-1] in ("Junk", "Unqualified") else None
		name = cc.make_lead(self.abbr, seq, self.user(self.owner), walk, lost_reason=lost)
		self.ctx.event("CRM Lead", name, "Created", created, self.owner)
		rec = {"name": name, "kind": kind, "statuses": path}
		if kind in ("standard", "nurture", "early"):
			rec["convert_at"] = self.later(walk[-1][1], 1)
		return rec

	# ------------------------------------------------------------ deals

	def deal(self, lead: dict | None, kind: str, foreign: bool) -> dict:
		created = lead["convert_at"] if lead else self.ctx.ts(self.day0())
		path = self._deal_path(kind)
		movers = {self.rng.randrange(1, len(path)): "Mohan"} if foreign and len(path) > 1 else None
		walk = self.walk(path, created, movers)
		lost = self.rng.choice(LOST_REASONS) if path[-1] == "Lost" else None
		name = cc.make_deal(self.abbr, self.user(self.owner), walk, lead["name"] if lead else None, lost)
		self.ctx.event("CRM Deal", name, "Created", created, self.owner)
		if lead:
			cc.mark_converted(lead["name"], created)
		rec = {"name": name, "kind": kind, "lead": lead["name"] if lead else None, "statuses": path, "foreign": bool(movers)}
		if path[-1] == "Won" and self.rng.random() < self.profile["quote_share"]:
			rec["quotation"] = self._quote(name, walk[-1][1])
		rec["proposal_days"] = _days_in(walk, "Proposal/Quotation")
		return rec

	def _deal_path(self, kind: str) -> list:
		if kind == "won":
			return list(LADDER)
		if kind == "fast":
			return ["Qualification", "Proposal/Quotation", "Negotiation", "Won"]
		if kind == "jump":
			return LADDER[: 1 + self.rng.randrange(2)] + ["Won"]
		if kind == "lost":
			return LADDER[: 1 + self.rng.randrange(5)] + ["Lost"]
		if kind == "reopen":
			return ["Qualification", "Lost", "Qualification", "Demo/Making"]
		return LADDER[: 1 + self.rng.randrange(4)]

	def _quote(self, deal: str, won_at) -> str:
		day = getdate(won_at + timedelta(days=1 + self.rng.randrange(2)))
		name = cc.make_quotation(self.company, deal, day, self.user(self.owner))
		self.ctx.life("Quotation", name, self.owner, day)
		return name


def _days_in(walk: list, status: str):
	for (st, ts, _), nxt in zip(walk, walk[1:], strict=False):
		if st == status:
			return (nxt[1] - ts).total_seconds() / 86400
	return None


def _summary(company: str, leads: list, deals: list, events: int, profile: dict) -> dict:
	from statistics import median

	by = lambda rows, *kinds: sorted(r["name"] for r in rows if r["kind"] in kinds)  # noqa: E731
	days = [d["proposal_days"] for d in deals if d["proposal_days"] is not None]
	return {
		"leads": len(leads),
		"deals": len(deals),
		"events": events,
		"converted_leads": sorted(r["name"] for r in leads if r.get("convert_at")),
		"direct_deals": sorted(d["name"] for d in deals if not d["lead"]),
		"quotations": sorted(d["quotation"] for d in deals if d.get("quotation")),
		"early_leads": by(leads, "early"),
		"jump_deals": by(deals, "jump"),
		"reopen_deals": by(deals, "reopen"),
		"foreign_deals": sorted(d["name"] for d in deals if d["foreign"]),
		"proposal_median_days": round(median(days), 2) if days else None,
		"planted": {k: profile[k] for k in ("leads", "deals", "direct", "foreign_moves")},
	}


def lead_truth(summary: dict, variants: list) -> dict:
	"""An early conversion is a Path exception on the deal it raised (Lead·Contacted -> CRM Deal); the silent Contacted ->
	Qualified that follows is designed (Standard qualification), so the lead itself raises none."""
	early = [] if "Convert before qualifying" in variants else summary["early_leads"]
	deals = frappe.get_all("CRM Deal", filters={"lead": ["in", early]}, pluck="name") if early else []
	return {
		"cases": summary["leads"],
		"orphans": 0,
		"path_exception_leads": sorted(deals),
		"role_exception_leads": [],
	}


def deal_truth(summary: dict, variants: list) -> dict:
	paths = summary["jump_deals"] + ([] if "Re-open" in variants else summary["reopen_deals"])
	return {"cases": summary["deals"], "orphans": 0, "path_exception_deals": sorted(paths), "role_exception_deals": summary["foreign_deals"]}
