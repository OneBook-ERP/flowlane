"""Standard test library (standard §2.2, §5 `STD-<CYCLE>-T-<nn>`; Plan 12 Task 2, R104).

Drafted from the catalogue: one happy-path test per variant (Given its first step with the mandatory fields, When each
step's action, Then each next document exists linked to the previous one), one negative test per blocking rule whose
plain text is known (once per step DocType, on the first variant that uses it), and the value of every setting gate
that opens an edge of the variant. Templates keep placeholders; `adopt` renders them with a design's values:

- `{{setting:<Settings DocType>.<field>}}` — the design's chosen value (Plan 13 Intel Setting Choice), else the site's;
- `{{mandatory:<DocType>}}` — the mandatory fields a user fills (from the step card);
- `{{step:<step_code>}}` — the catalogue step title.

IDs come from a monotonic series per cycle: a retired library test keeps its ID and no ID is ever handed out twice.
"""

import json
import re

import frappe
from frappe.model.naming import getseries

from flowlane.intel.acceptance import gherkin
from flowlane.intel.acceptance.tests import TEST
from flowlane.intel.design.guard import intel_write

STD = "Intel Standard Test"
PLACEHOLDER = re.compile(r"\{\{\s*(setting|mandatory|step)\s*:\s*([^}]+?)\s*\}\}")
BLOCKING_EVENTS = {"before_insert", "before_validate", "validate", "before_save", "before_submit", "on_submit"}
SUBMIT_EVENTS = {"before_submit", "on_submit"}
RAW_NAME = re.compile(r"\b[a-z]+_[a-z0-9_]+\b|\bdocstatus\b")
CREATE_KINDS = ("Mapper", "Header Link", "Link Field", "Code", "Dashboard")


# ---------------------------------------------------------------- IDs and templates (pure where possible)


def next_std_id(cycle: str) -> str:
	prefix = f"STD-{cycle}-T-"
	return prefix + getseries(prefix, 2)


def render_template(template: str, values: dict) -> tuple[str, list[str]]:
	"""Placeholders replaced by `values[<kind>:<ref>]`; an unknown one is left readable (`[<ref>]`) and reported."""
	missing: list[str] = []

	def sub(m):
		key = f"{m.group(1)}:{m.group(2).strip()}"
		value = values.get(key)
		if value in (None, ""):
			if key not in missing:
				missing.append(key)
			return f"[{m.group(2).strip()}]"
		return str(value)

	return PLACEHOLDER.sub(sub, template or ""), missing


def placeholders(template: str) -> list[str]:
	return list(dict.fromkeys(f"{m.group(1)}:{m.group(2).strip()}" for m in PLACEHOLDER.finditer(template or "")))


def validate_standard_test(doc) -> None:
	before = doc.get_doc_before_save()
	if before and before.std_id != doc.std_id:
		frappe.throw(frappe._("A standard test keeps its ID"))
	text, _ = render_template(doc.scenario_template, {k: "x" for k in placeholders(doc.scenario_template)})
	try:
		gherkin.parse(text)
	except gherkin.GherkinError as e:
		frappe.throw(frappe._("Scenario template: {0}").format(str(e)))
	if doc.expected_chain:
		chain = json.loads(doc.expected_chain) if isinstance(doc.expected_chain, str) else doc.expected_chain
		if not isinstance(chain, list):
			frappe.throw(frappe._("The expected chain is a list of steps"))
		doc.expected_chain = json.dumps(chain)


# ---------------------------------------------------------------- drafting


def draft_inputs(cycle: str) -> dict:
	"""What the drafter reads: the cycle's available variants in seed order (default first), catalogue step codes and
	titles, each step DocType's blocking rules with plain text, and the setting gates (with field labels)."""
	from flowlane.intel.catalog.variants import resolve_variant_steps
	from flowlane.intel.nodes import split

	variants = []
	for v in frappe.get_all("Intel Variant", filters={"cycle": cycle}, fields=["name", "variant_name"], order_by="is_default desc, creation asc, name asc"):
		steps = resolve_variant_steps(v.variant_name, cycle)
		if steps and all(s.get("available") for s in steps):
			variants.append({"name": v.name, "variant": v.variant_name, "steps": [{k: s.get(k) for k in ("from_node", "to_node", "kind")} for s in steps]})
	catalog = frappe.get_all("Intel Catalog Step", filters={"cycle": cycle, "retired": 0, "client_specific": 0}, fields=["step_code", "node", "title"], order_by="step_code asc")
	codes = {}
	for c in catalog:
		codes.setdefault(c.node, c.step_code)
	doctypes = sorted({split(n)[0] for v in variants for s in v["steps"] for n in (s["from_node"], s["to_node"]) if n != "__new__"})
	rules = {dt: _blocking_rules(dt) for dt in doctypes}
	gates = []
	for g in frappe.get_all("Intel Setting Gate", fields=["settings_doctype", "fieldname", "effect", "from_doctype", "to_doctype"], order_by="settings_doctype asc, fieldname asc"):
		if g.effect != "Opens":
			continue
		try:
			label = frappe.get_meta(g.settings_doctype).get_label(g.fieldname)
		except Exception:
			label = g.fieldname
		gates.append({**g, "label": label})
	return {"cycle": cycle, "variants": variants, "codes": codes, "titles": {c.step_code: c.title for c in catalog}, "rules": rules, "gates": gates}


def _blocking_rules(doctype: str) -> list[dict]:
	from flowlane.intel.stepcard import card

	try:
		rules = card.get_card(doctype)["rules"]
	except Exception:
		frappe.log_error(title=f"Intel standard tests: no step card for {doctype}")
		return []
	return [{k: r.get(k) for k in ("plain", "message", "events", "disabled", "origin")} for r in rules]


def negative_rules(rules: list[dict]) -> list[dict]:
	"""Rules a negative test can quote: active, blocking on save or submit, with business plain text (no field names)
	and a message of at least four words; one per plain text."""
	out, seen = [], set()
	for r in sorted(rules, key=lambda r: (r.get("plain") or "", r.get("message") or "")):
		plain = " ".join((r.get("plain") or "").split())
		message = re.sub(r"\{[^}]*\}", "…", " ".join((r.get("message") or "").split())).replace('"', "'")
		events = {str(e).strip().lower().replace(" ", "_") for e in r.get("events") or []}
		if not plain or r.get("disabled") or not (events & BLOCKING_EVENTS) or RAW_NAME.search(plain):
			continue
		if len(re.findall(r"[A-Za-z]{2,}", message)) < 4 or message.lower().startswith("note"):
			continue
		if plain in seen:
			continue
		seen.add(plain)
		out.append({"plain": plain, "message": message, "submit": bool(events & SUBMIT_EVENTS) and not (events - SUBMIT_EVENTS)})
	return out


def draft_standard_tests(cycle: str) -> list[dict]:
	return draft_from(draft_inputs(cycle))


def draft_from(inputs: dict) -> list[dict]:
	"""Pure: the library drafts, in a fixed order (variants in seed order; per variant its happy path, then the
	negatives of DocTypes no earlier variant used). Each draft: variant, title, scenario_template, expected_chain,
	negative, step_node, draft_key."""
	from flowlane.intel.nodes import split

	codes, titles = inputs["codes"], inputs.get("titles", {})
	step = lambda node: f"{{{{step:{codes[node]}}}}}" if node in codes else node  # noqa: E731
	name = lambda node: titles.get(codes.get(node), node)  # noqa: E731
	out, negated = [], set()
	for v in inputs["variants"]:
		steps = v["steps"]
		chain = []
		for s in steps:
			for node in (s["from_node"], s["to_node"]):
				if node != "__new__" and node not in chain:
					chain.append(node)
		first = chain[0]
		given = [f"a {step(first)} with {{{{mandatory:{split(first)[0]}}}}}"]
		edges = {(split(s["from_node"])[0], split(s["to_node"])[0]) for s in steps}
		for g in inputs.get("gates", []):
			if (g["from_doctype"], g["to_doctype"]) in edges:
				given.append(f"{g['settings_doctype']} '{g['label']}' is {{{{setting:{g['settings_doctype']}.{g['fieldname']}}}}}")
		when, then = [f"the user submits the {step(first)}"], [f"the {step(first)} is submitted"]
		for s in steps:
			a, b, kind = s["from_node"], s["to_node"], s["kind"]
			if a == "__new__":
				continue
			if kind == "Payment Reference":
				when.append(f"the user records a {step(b)} against the {step(a)}")
				then.append(f"a {step(b)} exists linked to the {step(a)}")
			elif kind == "Return":
				when.append(f"the user makes a return against the {step(a)}")
				then.append(f"a return {step(b)} exists linked to the original {step(a)}")
			elif kind == "Amend":
				when.append(f"the user cancels and amends the {step(a)}")
				then.append(f"an amended {step(b)} exists linked to the cancelled {step(a)}")
			else:
				when.append(f"the user creates a {step(b)} from the {step(a)}")
				then.append(f"a {step(b)} exists linked to the {step(a)}")
		title = f"{v['variant']}: {name(first)}" + (f" to {name(chain[-1])}" if len(chain) > 1 else "")
		out.append(_draft(v, title, given, when, then, chain, chain[0], f"path|{v['variant']}"))
		for node in chain:
			doctype = split(node)[0]
			if doctype in negated:
				continue
			negated.add(doctype)
			for r in negative_rules(inputs["rules"].get(doctype, [])):
				title_n = f"{name(node)}: blocked when {r['plain']}"
				verb = "submits" if r["submit"] else "saves"
				out.append(
					_draft(v, title_n, [f"a {step(node)} with {{{{mandatory:{doctype}}}}}", r["plain"]], [f"the user {verb} it"],
						   [f"it is blocked with \"{r['message']}\""], [], node, f"rule|{doctype}|{r['plain']}")
				)
	return out


def _draft(v, title, given, when, then, chain, node, key) -> dict:
	scenario = gherkin.render(gherkin.Scenario(title, given, when, then))
	return {
		"variant": v["name"],
		"title": title,
		"scenario_template": scenario,
		"expected_chain": chain,
		"negative": gherkin.is_negative(gherkin.parse(scenario)),
		"step_node": node,
		"draft_key": key,
	}


def seed_drafts(cycle: str) -> dict:
	return seed_rows(cycle, draft_standard_tests(cycle))


def seed_rows(cycle: str, drafts: list[dict]) -> dict:
	"""Upsert drafts by their key (else variant + title): a Curated row is never overwritten, a Drafted row missing
	from the draft is retired (and comes back with its ID when it reappears); new drafts get the next IDs in order."""
	existing = frappe.get_all(STD, filters={"cycle": cycle}, fields=["name", "variant", "title", "source", "retired", "draft_key"])
	by_key = {r.draft_key: r for r in existing if r.draft_key}
	by_title = {(r.variant, r.title): r for r in existing}
	out = {"created": 0, "kept": 0, "retired": 0, "updated": 0}
	seen = set()
	with intel_write():
		for d in drafts:
			row = by_key.get(d["draft_key"]) or by_title.get((d["variant"], d["title"]))
			values = {**d, "expected_chain": json.dumps(d["expected_chain"]), "negative": int(d["negative"]), "cycle": cycle}
			if not row:
				frappe.get_doc({"doctype": STD, "source": "Drafted", **values}).insert(ignore_permissions=True)
				out["created"] += 1
				continue
			seen.add(row.name)
			if row.source == "Curated":
				out["kept"] += 1
				continue
			doc = frappe.get_doc(STD, row.name)
			before = {k: doc.get(k) for k in values}
			doc.update({**values, "retired": 0})
			if before != {k: doc.get(k) for k in values} or row.retired:
				doc.save(ignore_permissions=True)
				out["updated"] += 1
			else:
				out["kept"] += 1
		for r in existing:
			if r.name not in seen and r.source == "Drafted" and not r.retired:
				frappe.db.set_value(STD, r.name, "retired", 1)
				out["retired"] += 1
	return out


# ---------------------------------------------------------------- adoption into a design


def design_values(map: str, templates: list[str]) -> dict:
	"""Placeholder values for a design."""
	from flowlane.intel.graph.site_config import _current_value

	out = {}
	for key in dict.fromkeys(k for t in templates for k in placeholders(t)):
		kind, ref = key.split(":", 1)
		if kind == "setting":
			settings, _, field = ref.rpartition(".")
			out[key] = _chosen(map, settings, field)
			if out[key] is None:
				value = _current_value(settings, field)
				out[key] = value if value not in (None, "") else None
		elif kind == "mandatory":
			out[key] = mandatory_text(ref)
		else:
			out[key] = frappe.db.get_value("Intel Catalog Step", ref, "title")
	return out


def _chosen(map: str, settings: str, field: str):
	"""Plan 13's chosen setting value for the design, when that DocType exists."""
	if not frappe.db.table_exists("Intel Setting Choice"):
		return None
	try:
		return frappe.db.get_value("Intel Setting Choice", {"process_map": map, "settings_doctype": settings, "fieldname": field}, "chosen_value")
	except Exception:
		return None


def mandatory_text(doctype: str) -> str | None:
	"""The mandatory fields a user fills on the form (no default, not fetched or read-only); tables as 'at least one
	<label> row'."""
	from flowlane.intel.stepcard import card

	if not frappe.db.exists("DocType", doctype):
		return None
	try:
		fields = card.get_card(doctype)["fields"]
	except Exception:
		return None
	top = [f for f in fields if f.get("mandatory") and not f.get("table") and not f.get("read_only") and not f.get("hidden") and f.get("default") in (None, "") and not f.get("fetch_from") and f.get("label")]
	plain = [f["label"] for f in top if f.get("fieldtype") not in ("Table", "Table MultiSelect")]
	tables = [f["label"] for f in top if f.get("fieldtype") in ("Table", "Table MultiSelect")]
	parts = ", ".join(dict.fromkeys(plain)) or "no mandatory fields"
	return parts + "".join(f" and at least one {t} row" for t in dict.fromkeys(tables))


def adopt(map: str, variants: list[str] | None = None) -> dict:
	"""Standard tests for the design: each library test of the design's variants (or a negative on one of its steps)
	becomes a `Standard` acceptance test rendered with the design's values. Draft instances are re-rendered; Ready and
	Retired ones are left alone."""
	m = frappe.db.get_value("Flowlane Process Map", map, ["intel_cycle", "intel_variants"], as_dict=True)
	chosen = set(variants if variants is not None else json.loads(m.intel_variants or "[]"))
	nodes = set(frappe.get_all("Flowlane Map Step", filters={"process_map": map}, pluck="step_id"))
	library = frappe.get_all(
		STD,
		filters={"cycle": m.intel_cycle, "retired": 0},
		fields=["name", "std_id", "variant", "title", "scenario_template", "expected_chain", "negative", "step_node"],
		order_by="std_id asc",
	)
	variant_names = {v.name: v.variant_name for v in frappe.get_all("Intel Variant", filters={"cycle": m.intel_cycle}, fields=["name", "variant_name"])}
	wanted = [t for t in library if (t.step_node in nodes if t.negative else variant_names.get(t.variant) in chosen)]
	values = design_values(map, [t.scenario_template for t in wanted])
	have = {r.std_test: r for r in frappe.get_all(TEST, filters={"process_map": map, "kind": "Standard"}, fields=["name", "std_test", "status"])}
	codes = {s.step_id: s.intel_step_code for s in frappe.get_all("Flowlane Map Step", filters={"process_map": map}, fields=["step_id", "intel_step_code"])}
	out = {"created": 0, "refreshed": 0, "skipped": [], "missing": {}}
	with intel_write():
		for t in wanted:
			text, missing = render_template(t.scenario_template, values)
			if missing:
				out["missing"][t.std_id] = missing
			chain = json.loads(t.expected_chain or "[]")
			fields = {"title": t.title, "scenario": text, "expected_chain": json.dumps(chain) if chain else None, "variant": variant_names.get(t.variant), "step_code": codes.get(t.step_node)}
			row = have.get(t.name)
			if not row:
				frappe.get_doc({"doctype": TEST, "process_map": map, "kind": "Standard", "std_test": t.name, "status": "Draft", **fields}).insert(ignore_permissions=True)
				out["created"] += 1
			elif row.status == "Draft":
				doc = frappe.get_doc(TEST, row.name)
				doc.update(fields)
				doc.save(ignore_permissions=True)
				out["refreshed"] += 1
			else:
				out["skipped"].append(t.std_id)
	return out
