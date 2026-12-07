"""OneBook catalog demo (Plan 13) on Demo Trading Co P2P and O2C, and setting choices for Demo Retail Co.

    bench --site intel.localhost execute flowlane.intel.demo.catalog_demo.setup
    bench --site intel.localhost execute flowlane.intel.demo.catalog_demo.teardown

What it builds (idempotent: choices by setting, outputs by name, integrations by system, migration rows by entity).
Every record setup creates is listed in a manifest (the `intel_catalog_demo` default); teardown deletes exactly those
that no signed pack holds, and nothing else.
- setting choices: the OneBook recommendations drafted on all four designs; on Trading the client confirms them, with
  three reasoned deviations (over-receipt 5 % for goods sold by weight; no sales order and no delivery note required for
  counter sales) and two reasoned confirmations (PO required: capex control; over-billing 0: strict 3-way match);
- outputs (Trading): the standard reports, prints and notifications kept; the capex PO print recorded as New for the
  C6 requirement, a capex spend report as New for the C7 requirement;
- integrations (Trading): supplier portal (P2P, I2 requirement), e-invoice portal via india_compliance (O2C, M1
  requirement), bank statement import (O2C, inbound, no requirement yet);
- data migration (Trading): the catalog entities with source, volumes, owners, checks and the 2027-03-31 cut-off;
- Trading P2P and O2C re-signed at the current schema: stage A, then B. Setup refuses before it changes anything when
  the latest signed A or B of a Trading design is not the demo's or the design no longer rebuilds to it (R125);
  `setup(force_resign=True)` signs anyway. Retail is never signed here.
Server Scripts stay disabled.
"""

import json

import frappe

from flowlane.intel.catalog import settings
from flowlane.intel.demo.acceptance_demo import _changed_since_demo, _sign_b
from flowlane.intel.demo.register_demo import RETAIL, TRADING, _map
from flowlane.intel.design.guard import intel_write
from flowlane.intel.register import inventories
from flowlane.intel.register.requirement import PURGE_FLAG, REQUIREMENT
from flowlane.intel.signoff.snapshot import SNAPSHOT_SCHEMA

MANIFEST = "intel_catalog_demo"
KINDS = ("choices", "outputs", "integrations", "migration", "packs")
PACK = "Intel Signed Pack"
DEMO_DESIGNATION = "Demo approver"
JS_REASON = "Demo: step JavaScript reviewed by hand"
CUT_OFF = "2027-03-31"

# cycle -> {setting key suffix: (chosen value, reason)}; values equal to the recommendation are reasoned confirmations
CHOICES = {
	"P2P": {
		"Buying Settings.po_required": ("Yes", "Capex control: every purchase invoice traces to an approved PO"),
		"Accounts Settings.over_billing_allowance": ("0", "Strict 3-way match: never pay above the PO"),
		"Stock Settings.over_delivery_receipt_allowance": ("5", "Steel and cable arrive by weight: the store may receive up to 5 % over the order"),
	},
	"O2C": {
		"Selling Settings.so_required": ("No", "Counter sales: walk-in customers are invoiced without a sales order"),
		"Selling Settings.dn_required": ("No", "Counter sales: goods are handed over when the invoice is paid, so no delivery note"),
	},
}
# (requirement suffix, output type, name, use)
OUTPUTS = {
	"P2P": [("R009", "Print Format", "Purchase Order - Capex", "New"), ("R010", "Report", "Capex spend by budget code", "New")],
	"O2C": [],
}
# (requirement suffix | None, values)
INTEGRATIONS = {
	"P2P": [
		("R012", {"direction": "Both", "system": "Supplier portal", "trigger": "Purchase Order submitted; supplier confirms on the portal", "payload": "Purchase Order, confirmation and delivery date", "frequency": "Nightly", "error_handling": "Failed pushes are listed each morning; the buyer phones the supplier", "owner_name": "Purchase team", "status": "Agreed"}),
	],
	"O2C": [
		("R002", {"direction": "Outbound", "system": "GST e-invoice portal (india_compliance)", "trigger": "Sales Invoice submitted", "payload": "Sales Invoice, returns IRN and QR code", "frequency": "On submit", "error_handling": "The invoice stays without an IRN and shows the portal message; accounts retries", "owner_name": "Accounts team", "status": "Agreed"}),
		(None, {"direction": "Inbound", "system": "Bank statement (HDFC)", "trigger": "Statement file downloaded each morning", "payload": "Bank Transaction rows for reconciliation", "frequency": "Daily", "error_handling": "Rows that do not match stay unreconciled for the accountant", "owner_name": "Accounts team", "status": "Proposed"}),
	],
}
# entity -> (source, volume, cleansing owner, checks)
MIGRATION = {
	"P2P": {
		"Supplier Group": ("Tally ledger groups", 12, "Accounts team", "Every supplier's group exists"),
		"Supplier": ("Tally sundry creditors", 420, "Purchase team", "Count matches; GSTINs valid; no duplicates by GSTIN"),
		"Address": ("Tally ledger addresses", 450, "Purchase team", "Every supplier has a billing address with a state"),
		"Contact": ("Buyers' address book", 380, "Purchase team", "Every active supplier has one contact with an email"),
		"Item Group": ("Tally stock groups", 40, "Stores team", "Every item's group exists"),
		"Item": ("Tally stock items", 3100, "Stores team", "Count matches; units mapped; no duplicate names"),
		"Item Price": ("Last purchase rates", 2600, "Purchase team", "Spot-check 50 prices against the last invoices"),
		"Purchase Order": ("Open orders in Tally", 85, "Purchase team", "Open value matches the pending order report"),
		"Purchase Invoice": ("Unpaid bills at cut-off", 140, "Accounts team", "Opening payables equal the Tally creditors balance"),
	},
	"O2C": {
		"Customer Group": ("Tally ledger groups", 8, "Accounts team", "Every customer's group exists"),
		"Territory": ("Sales regions", 6, "Sales team", "Every customer's territory exists"),
		"Customer": ("Tally sundry debtors", 1250, "Sales team", "Count matches; GSTINs valid; credit limits carried"),
		"Address": ("Tally ledger addresses", 1300, "Sales team", "Every customer has a billing address with a state"),
		"Contact": ("Sales address book", 900, "Sales team", "Every active customer has one contact with an email"),
		"Item": ("Tally stock items", 3100, "Stores team", "Same items as P2P: loaded once"),
		"Item Price": ("Current price list", 2900, "Sales team", "Spot-check 50 prices against the printed list"),
		"Sales Order": ("Open orders in Tally", 60, "Sales team", "Open value matches the pending order report"),
		"Sales Invoice": ("Unpaid invoices at cut-off", 310, "Accounts team", "Opening receivables equal the Tally debtors balance"),
	},
}


def manifest() -> dict:
	stored = frappe.db.get_value("DefaultValue", {"parent": "__default", "defkey": MANIFEST}, "defvalue")  # uncached
	data = json.loads(stored or "{}")
	return {k: list(data.get(k, [])) for k in KINDS}


def _remember(kind: str, names: list) -> None:
	data = manifest()
	new = [n for n in names if n not in data[kind]]
	if new:
		data[kind] += new
		frappe.db.set_default(MANIFEST, json.dumps(data))


def setup(commit: bool = True, force_resign: bool = False) -> dict:
	frappe.set_user("Administrator")
	trading = {c: _map(c, TRADING) for c in ("P2P", "O2C")}
	retail = {c: _map(c, RETAIL) for c in ("P2P", "O2C")}
	if not force_resign:
		changed = [why for m in trading.values() for why in (_changed_since_demo(m, stage) for stage in ("A", "B")) if why]
		if changed:
			frappe.throw(f"design changed since demo signed it: {'; '.join(changed)}; re-run with force_resign=True")
	out = {"maps": {"trading": trading, "retail": retail}}
	for cycle, m in retail.items():
		out[f"retail_{cycle}_choices"] = _choices(m, {}, confirm=False)
	for cycle, m in trading.items():
		out[f"{cycle}_choices"] = _choices(m, CHOICES[cycle], confirm=True)
		out[f"{cycle}_outputs"] = _outputs(m, OUTPUTS[cycle])
		out[f"{cycle}_integrations"] = _integrations(m, INTEGRATIONS[cycle])
		out[f"{cycle}_migration"] = _migration(m, MIGRATION[cycle])
	out["packs"] = {}
	for cycle, m in trading.items():
		a = _sign_a(m)
		b = _sign_b(m)
		_remember("packs", [r["pack"] for r in (a, b) if r.get("note") != "already signed"])
		out["packs"][cycle] = {"A": a, "B": b}
	if commit:
		frappe.db.commit()  # nosemgrep: demo data is committed on purpose
	return out


def _req(map: str, suffix: str | None) -> str | None:
	if not suffix:
		return None
	name = frappe.db.get_value(REQUIREMENT, {"process_map": map, "req_id": ["like", f"%-{suffix}"]})
	if not name:
		frappe.throw(f"Requirement {suffix} is missing on {map}: run register_demo first")
	return name


def _choices(map: str, decided: dict, confirm: bool) -> dict:
	have = set(frappe.get_all(settings.CHOICE, filters={"process_map": map}, pluck="name"))
	drafted = settings.draft_choices(map)
	_remember("choices", [n for n in frappe.get_all(settings.CHOICE, filters={"process_map": map}, pluck="name") if n not in have])
	cycle = frappe.db.get_value("Flowlane Process Map", map, "intel_cycle")
	changed = 0
	with intel_write():
		for row in frappe.get_all(settings.CHOICE, filters={"process_map": map}, fields=["name", "setting_item"]):
			doc = frappe.get_doc(settings.CHOICE, row.name)
			suffix = row.setting_item.split(":", 1)[1]
			values = {"client_confirmed": 1 if confirm else doc.client_confirmed}
			if suffix in decided:
				values.update(chosen_value=decided[suffix][0], reason=decided[suffix][1], decided_by="Administrator")
			if any(str(doc.get(k) or "") != str(v or "") for k, v in values.items()):
				doc.update(values)
				doc.save(ignore_permissions=True)
				changed += 1
	return {"drafted": drafted, "changed": changed, "cycle": cycle}


def _outputs(map: str, rows: list) -> dict:
	have = set(frappe.get_all(inventories.OUTPUT, filters={"process_map": map}, pluck="name"))
	kept = inventories.draft_outputs(map)
	with intel_write():
		for suffix, output_type, ref_name, use in rows:
			if frappe.db.exists(inventories.OUTPUT, {"process_map": map, "output_type": output_type, "ref_name": ref_name}):
				continue
			frappe.get_doc({"doctype": inventories.OUTPUT, "process_map": map, "output_type": output_type, "ref_name": ref_name, "use": use, "requirement": _req(map, suffix)}).insert(ignore_permissions=True)
	_remember("outputs", [n for n in frappe.get_all(inventories.OUTPUT, filters={"process_map": map}, pluck="name") if n not in have])
	return {"kept_standard": kept, "total": frappe.db.count(inventories.OUTPUT, {"process_map": map})}


def _integrations(map: str, rows: list) -> list[str]:
	out = []
	with intel_write():
		for suffix, values in rows:
			name = frappe.db.get_value(inventories.INTEGRATION, {"process_map": map, "system": values["system"]})
			if not name:
				name = frappe.get_doc({"doctype": inventories.INTEGRATION, "process_map": map, "requirement": _req(map, suffix), **values}).insert(ignore_permissions=True).name
				_remember("integrations", [name])
			out.append(name)
	return out


def _migration(map: str, rows: dict) -> dict:
	have = set(frappe.get_all(inventories.ENTITY, filters={"process_map": map}, pluck="name"))
	inventories.draft_migration(map)
	_remember("migration", [n for n in frappe.get_all(inventories.ENTITY, filters={"process_map": map}, pluck="name") if n not in have])
	changed = 0
	with intel_write():
		for name, entity in frappe.get_all(inventories.ENTITY, filters={"process_map": map}, fields=["name", "entity"], as_list=True):
			if entity not in rows:
				continue
			source, volume, owner, checks = rows[entity]
			doc = frappe.get_doc(inventories.ENTITY, name)
			values = {"source_system": source, "volume": volume, "cleansing_owner": owner, "cut_off": CUT_OFF, "checks": checks}
			if any(str(doc.get(k) or "") != str(v) for k, v in values.items()):
				doc.update(values)
				doc.save(ignore_permissions=True)
				changed += 1
	return {"entities": frappe.db.count(inventories.ENTITY, {"process_map": map}), "changed": changed}


def _sign_a(map: str) -> dict:
	"""Stage A at the current schema: kept when the latest signed A is already at it and still rebuilds."""
	from flowlane.intel.api import pack as pack_api
	from flowlane.intel.signoff import pack as pack_module
	from flowlane.intel.signoff import stages

	current = stages.current_a_pack(map)
	if current and json.loads(frappe.db.get_value(PACK, current, "snapshot")).get("schema", 0) >= SNAPSHOT_SCHEMA:
		return {"pack": current, "note": "already signed"}
	sigs = [{"scope": s, "user": "Administrator", "designation": DEMO_DESIGNATION} for s in pack_api.prepare_submit(map, "A")["scopes"]]
	try:
		pack = pack_module.submit_for_review(map, sigs, stage="A")
	except frappe.ValidationError:
		frappe.clear_messages()
		pack = pack_module.submit_for_review(map, sigs, js_unread_reason=JS_REASON, stage="A")
	for scope in frappe.get_all("Intel Signatory", filters={"parent": pack, "parenttype": PACK, "status": "Pending"}, pluck="scope"):
		pack_module.act(pack, scope, "Approve", "Demo data: approved by Administrator")
	return {"pack": pack, "version": frappe.db.get_value(PACK, pack, "version"), "status": frappe.db.get_value(PACK, pack, "status")}


def teardown(commit: bool = True) -> dict:
	"""Delete exactly what setup recorded in its manifest and no signed pack holds (outputs, integrations and migration
	rows a B pack holds stay, as do choices an A pack holds; integration IDs are never reused). Packs are never removed."""
	frappe.set_user("Administrator")
	data = manifest()
	maps = [_map(c, co) for c in ("P2P", "O2C") for co in (TRADING, RETAIL)]
	held = _held(maps)
	doctypes = {"choices": settings.CHOICE, "outputs": inventories.OUTPUT, "integrations": inventories.INTEGRATION, "migration": inventories.ENTITY}
	removed = {k: 0 for k in doctypes}
	kept = {"packs": data["packs"], **{k: [] for k in doctypes}}
	previous = frappe.flags.get(PURGE_FLAG), frappe.flags.get("intel_register_purge")
	frappe.flags[PURGE_FLAG] = frappe.flags["intel_register_purge"] = True
	try:
		with intel_write():
			for kind, doctype in doctypes.items():
				for name in data[kind]:
					doc = frappe.db.get_value(doctype, name, ["process_map", "owner"], as_dict=True)
					if not doc or doc.process_map not in maps or doc.owner != "Administrator":
						continue
					if _key(kind, doctype, name) in held[kind]:
						kept[kind].append(name)
						continue
					frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)
					removed[kind] += 1
	finally:
		frappe.flags[PURGE_FLAG], frappe.flags["intel_register_purge"] = previous
	frappe.db.set_default(MANIFEST, json.dumps(kept))
	if commit:
		frappe.db.commit()  # nosemgrep: demo data
	return removed


def _key(kind: str, doctype: str, name: str):
	if kind == "choices":
		return frappe.db.get_value(doctype, name, "setting_item")
	if kind == "outputs":
		return tuple(frappe.db.get_value(doctype, name, ["output_type", "ref_name"]))
	if kind == "integrations":
		return frappe.db.get_value(doctype, name, "int_id")
	return frappe.db.get_value(doctype, name, "entity")


def _held(maps: list) -> dict:
	"""Rows any signed (or pending) pack of the demo designs holds, by business key."""
	held = {"choices": set(), "outputs": set(), "integrations": set(), "migration": set()}
	for snap in frappe.get_all(PACK, filters={"process_map": ["in", maps]}, pluck="snapshot"):
		s = json.loads(snap or "{}")
		held["choices"] |= {r["setting"] for r in s.get("settings", [])}
		held["outputs"] |= {(r["output_type"], r["ref_name"]) for r in s.get("outputs", [])}
		held["integrations"] |= {r["int_id"] for r in s.get("integrations", [])}
		held["migration"] |= {r["entity"] for r in s.get("migration", [])}
	return held
