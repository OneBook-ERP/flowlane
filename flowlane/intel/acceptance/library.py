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


# ---------------------------------------------------------------- the curated library (OneBook catalog, Plan 13)


def validate_curated(rows: list[dict], variants: set | list, setting_keys: set | list) -> list[str]:
	"""Pure: problems of a curated file — an unknown variant, a {{setting:…}} placeholder for a setting outside the
	settings inventory (`<Settings DocType>.<field>`), a scenario that is not valid Gherkin, a duplicate std_id or key."""
	problems, ids, keys = [], set(), set()
	variants, setting_keys = set(variants), set(setting_keys)
	for i, row in enumerate(rows, 1):
		label = row.get("std_id") or row.get("title") or f"row {i}"
		if row.get("variant") not in variants:
			problems.append(f"{label}: unknown variant {row.get('variant')}")
		for key in placeholders(row.get("scenario_template")):
			kind, ref = key.split(":", 1)
			if kind == "setting" and ref not in setting_keys:
				problems.append(f"{label}: setting {ref} is not in the settings inventory")
		text, _ = render_template(row.get("scenario_template"), {k: "x" for k in placeholders(row.get("scenario_template"))})
		try:
			gherkin.parse(text)
		except gherkin.GherkinError as e:
			problems.append(f"{label}: {e}")
		if row.get("std_id"):
			if row["std_id"] in ids:
				problems.append(f"{label}: duplicate std_id")
			ids.add(row["std_id"])
		if row.get("draft_key"):
			if row["draft_key"] in keys:
				problems.append(f"{label}: duplicate key {row['draft_key']}")
			keys.add(row["draft_key"])
	return problems


def load_curated(rows: list[dict], version: str | None = None) -> dict:
	"""Load curated rows (each with its `cycle`) as `source = Curated`. A row keeps its catalog `std_id` (a drafted row
	curated in place keeps the ID Plan 12 gave it); a row without one is matched by its key, else gets the next ID of the
	series. Rows of the loaded cycles that the file does not hold are retired, never deleted (IDs are never reused).
	Returns {created, updated, retired, skipped, ids}: `ids` maps each row's key to its std_id."""
	out = {"created": 0, "updated": 0, "retired": 0, "skipped": [], "ids": {}}
	cycles = sorted({r["cycle"] for r in rows})
	existing = frappe.get_all(STD, filters={"cycle": ["in", cycles or [""]]}, fields=["name", "cycle", "draft_key", "retired", "source"])
	by_key = {(r.cycle, r.draft_key): r for r in existing if r.draft_key}
	by_id = {r.name: r for r in existing}
	for cycle in cycles:  # the series never hands out an ID the catalog already names
		top = max([int(r["std_id"].rsplit("-", 1)[1]) for r in rows if r["cycle"] == cycle and r.get("std_id")] or [0])
		_bump_series(f"STD-{cycle}-T-", top)
	collided = collisions(rows, by_id, by_key)
	if collided:  # a curated ID the site uses for another test: the whole cycle waits, nothing is retired (I5)
		out["skipped"] += [f"Standard tests {', '.join(cycles)} not loaded: {c}" for c in collided]
		frappe.log_error(title="OneBook catalog: standard test IDs collide", message="\n".join(collided))
		return out
	kept = set()
	with intel_write():
		for row in rows:
			key = row.get("draft_key")
			site = by_id.get(row.get("std_id")) if row.get("std_id") else by_key.get((row["cycle"], key))
			values = _curated_values(row, version)
			if site:
				doc = frappe.get_doc(STD, site.name)
				before = {k: doc.get(k) for k in values}
				doc.update(values)
				if before != {k: doc.get(k) for k in values}:
					doc.save(ignore_permissions=True)
					out["updated"] += 1
				name = site.name
			else:
				doc = frappe.get_doc({"doctype": STD, **values})
				doc.flags.catalog_std_id = row.get("std_id")
				name = doc.insert(ignore_permissions=True).name
				out["created"] += 1
			kept.add(name)
			out["ids"][key or name] = name
		for r in existing:
			if r.name not in kept and not r.retired:
				frappe.db.set_value(STD, r.name, "retired", 1)
				out["retired"] += 1
	return out


def collisions(rows: list[dict], by_id: dict, by_key: dict) -> list[str]:
	"""Curated rows whose catalog ID is a different test on this site (its draft key differs)."""
	out = []
	for row in rows:
		key = row.get("draft_key")
		site = by_id.get(row.get("std_id")) if row.get("std_id") else by_key.get((row["cycle"], key))
		if site and key and site.draft_key and site.draft_key != key:
			out.append(f"{site.name} on this site is another test ({site.draft_key}), the catalog's is {key}")
	return out


def _curated_values(row: dict, version: str | None) -> dict:
	text = row["scenario_template"]
	rendered, _ = render_template(text, {k: "x" for k in placeholders(text)})
	return {
		"cycle": row["cycle"],
		"variant": f"{row['cycle']}-{row['variant']}",
		"title": row["title"],
		"scenario_template": text,
		"expected_chain": json.dumps(row.get("expected_chain") or []),
		"negative": int(gherkin.is_negative(gherkin.parse(rendered))),
		"step_node": row.get("step_node"),
		"draft_key": row.get("draft_key"),
		"source": "Curated",
		"retired": 0,
		"catalog_version": version,
	}


def _bump_series(prefix: str, at_least: int) -> None:
	"""The series never hands out an ID below `at_least` (portable: no MariaDB-only upsert, M11)."""
	if at_least <= 0:
		return
	series = frappe.qb.DocType("Series")
	current = frappe.qb.from_(series).select(series.current).where(series.name == prefix).for_update().run()
	if not current:
		frappe.qb.into(series).columns(series.name, series.current).insert(prefix, at_least).run()
	elif (current[0][0] or 0) < at_least:
		frappe.qb.update(series).set(series.current, at_least).where(series.name == prefix).run()


def load_seed(seed: dict) -> dict:
	"""The catalog loader (onebook.ensure_onebook_catalog): standard_tests_<cycle>.json of each curated cycle, checked
	first (validate_curated); a cycle whose file has problems is not loaded at all, so nothing is retired by mistake."""
	from flowlane.intel.catalog.onebook import rows_of

	out = {"count": 0, "skipped": []}
	for cycle in seed["cycles"]:
		rows = [{**r, "cycle": cycle} for r in rows_of(f"standard_tests_{cycle.lower()}.json")]
		if not rows:
			continue
		variants = set(frappe.get_all("Intel Variant", filters={"cycle": cycle}, pluck="variant_name"))
		settings = {
			f"{s.settings_doctype}.{s.fieldname}"
			for s in frappe.get_all("Intel Setting Item", filters={"cycle": cycle, "retired": 0}, fields=["settings_doctype", "fieldname"])
		}
		problems = validate_curated(rows, variants, settings)
		if problems:
			out["skipped"] += [f"Standard tests {cycle} not loaded: {p}" for p in problems]
			continue
		result = load_curated(rows, seed["version"])
		out["count"] += len(result["ids"])
		out["skipped"] += result["skipped"]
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
	"""Plan 13's chosen setting value for the design (its own row, else the company's shared choice, I1)."""
	from flowlane.intel.catalog import settings as catalog_settings

	company = frappe.db.get_value("Flowlane Process Map", map, "intel_company")
	choice = catalog_settings.choice_for(map, catalog_settings.company_choices(company).get((settings, field)))
	return choice.chosen_value if choice else None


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
