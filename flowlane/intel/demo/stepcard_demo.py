"""Step-card demo (Plan 10): a few realistic, user-made customisations of Purchase Order on the demo site.

All of them are inert for existing documents and for governance: every new rule only bites on a capex order
(`custom_capex`, default 0) — the budget code, the "Required By" date (mandatory_depends_on), the Goods Receipt Note
button and the project filter — and the Server Script is saved, and kept, disabled (an enabled DocType Event script raises ServerScriptNotEnabled on every save of a bench that
disables scripts). Purchase Order is already *Configured* (its approval workflow), so no design changes.

    bench --site intel.localhost execute flowlane.intel.demo.stepcard_demo.setup
    bench --site intel.localhost execute flowlane.intel.demo.stepcard_demo.teardown
"""

import frappe

PO = "Purchase Order"
FIELDS = (
	{
		"fieldname": "custom_capex",
		"label": "Capital expenditure",
		"fieldtype": "Check",
		"insert_after": "schedule_date",
		"description": "Tick for an asset purchase; it needs a budget code.",
	},
	{
		"fieldname": "custom_budget_code",
		"label": "Budget code",
		"fieldtype": "Data",
		"insert_after": "custom_capex",
		"depends_on": "eval:doc.custom_capex",
		"mandatory_depends_on": "eval:doc.custom_capex",
	},
)
SETTER = {"field_name": "schedule_date", "property": "mandatory_depends_on", "property_type": "Code", "value": "eval:doc.custom_capex"}
LEGACY_SETTER = {"field_name": "schedule_date", "property": "reqd"}  # the first demo made Required By mandatory on every PO
CLIENT_SCRIPT = "Purchase Order - Capex"
CLIENT_JS = """frappe.ui.form.on("Purchase Order", {
	refresh(frm) {
		if (frm.doc.docstatus === 1 && frm.doc.custom_capex) {
			frm.add_custom_button(__("Goods Receipt Note"), () => {
				frappe.model.open_mapped_doc({
					method: "erpnext.buying.doctype.purchase_order.purchase_order.make_purchase_receipt",
					frm: frm,
				});
			}, __("Create"));
		}
		if (frm.doc.custom_capex) {
			frm.set_query("project", () => ({ filters: { status: "Open", company: frm.doc.company } }));
		}
	},
	custom_capex(frm) {
		frm.toggle_reqd("custom_budget_code", frm.doc.custom_capex);
	},
});
"""
SERVER_SCRIPT = "Purchase Order - Capex budget check"
SERVER_PY = """if doc.custom_capex and doc.grand_total > 500000 and not doc.custom_budget_code:
	frappe.throw("Capex orders above 5,00,000 need a budget code before submission")

if doc.custom_capex:
	frappe.get_doc({
		"doctype": "ToDo",
		"description": "Capitalise asset bought on " + doc.name,
		"reference_type": "Purchase Order",
		"reference_name": doc.name,
		"allocated_to": doc.owner,
	}).insert(ignore_permissions=True)
"""
NOTIFICATION = "Capex PO submitted"
ASSIGNMENT = "Capex PO review"
PRINT_FORMAT = "Purchase Order - Capex"
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def setup() -> dict:
	made = {
		"custom_fields": [_custom_field(f) for f in FIELDS],
		"property_setter": _property_setter(),
		"client_script": _ensure(
			"Client Script", CLIENT_SCRIPT, {"dt": PO, "view": "Form", "enabled": 1, "script": CLIENT_JS}, sync=("script",)
		),
		"server_script": _ensure(
			"Server Script",
			SERVER_SCRIPT,
			# disabled, also when an earlier run left it enabled: an enabled DocType Event script makes every PO save
			# throw on a bench with scripts disabled
			{"script_type": "DocType Event", "reference_doctype": PO, "doctype_event": "Before Submit", "script": SERVER_PY, "disabled": 1},
			sync=("disabled",),
		),
		"notification": _ensure(
			"Notification",
			NOTIFICATION,
			{
				"document_type": PO,
				"event": "Submit",
				"channel": "Email",
				"enabled": 1,
				"condition": "doc.custom_capex == 1",
				"subject": "Capex order {{ doc.name }} submitted",
				"message": "Capex order {{ doc.name }} for {{ doc.grand_total }} was submitted; book the asset on receipt.",
				"recipients": [{"receiver_by_role": "Purchase Manager"}, {"receiver_by_document_field": "owner"}],
			},
		),
		"assignment_rule": _ensure(
			"Assignment Rule",
			ASSIGNMENT,
			{
				"document_type": PO,
				"priority": 1,
				"rule": "Round Robin",
				"description": "Capex orders go to a purchase manager for review.",
				"assign_condition": "custom_capex == 1",
				"assignment_days": [{"day": d} for d in DAYS],
				"users": [{"user": u} for u in _purchase_managers()],
			},
		),
		"print_format": _ensure(
			"Print Format",
			PRINT_FORMAT,
			{
				"doc_type": PO,
				"standard": "No",
				"custom_format": 1,
				"print_format_type": "Jinja",
				"html": "<h2>Capex order {{ doc.name }}</h2><p>Budget code: {{ doc.custom_budget_code or '-' }}</p>",
			},
		),
	}
	frappe.db.commit()
	frappe.clear_cache(doctype=PO)
	return made


def teardown() -> None:
	for doctype, name in (
		("Print Format", PRINT_FORMAT),
		("Assignment Rule", ASSIGNMENT),
		("Notification", NOTIFICATION),
		("Server Script", SERVER_SCRIPT),
		("Client Script", CLIENT_SCRIPT),
	):
		frappe.delete_doc(doctype, name, force=True, ignore_missing=True)
	for key in (_setter_key(), _setter_key(LEGACY_SETTER)):
		setter = frappe.db.get_value("Property Setter", {"doc_type": PO, **key, "is_system_generated": 0}, "name")
		if setter:
			frappe.delete_doc("Property Setter", setter, force=True)
	for f in reversed(FIELDS):
		frappe.delete_doc("Custom Field", f"{PO}-{f['fieldname']}", force=True, ignore_missing=True)
	frappe.db.commit()
	frappe.clear_cache(doctype=PO)


def _custom_field(values: dict) -> str:
	name = f"{PO}-{values['fieldname']}"
	if not frappe.db.exists("Custom Field", name):
		frappe.get_doc({"doctype": "Custom Field", "dt": PO, "is_system_generated": 0, **values}).insert(ignore_permissions=True)
	return name


def _setter_key(setter: dict = SETTER) -> dict:
	return {"doctype_or_field": "DocField", "field_name": setter["field_name"], "property": setter["property"]}


def _property_setter() -> str:
	legacy = frappe.db.get_value("Property Setter", {"doc_type": PO, **_setter_key(LEGACY_SETTER), "is_system_generated": 0}, "name")
	if legacy:
		frappe.delete_doc("Property Setter", legacy, force=True)
	name = frappe.db.get_value("Property Setter", {"doc_type": PO, **_setter_key()}, "name")
	if name:
		return name
	doc = frappe.get_doc(
		{"doctype": "Property Setter", "doctype_or_field": "DocField", "doc_type": PO, "is_system_generated": 0, **SETTER}
	).insert(ignore_permissions=True)
	return doc.name


def _ensure(doctype: str, name: str, values: dict, sync: tuple = ()) -> str:
	"""Create the record if missing; on an existing record, reset the `sync` fields to the demo's values (M8)."""
	if not frappe.db.exists(doctype, name):
		frappe.get_doc({"doctype": doctype, "__newname": name, "name": name, **values}).insert(ignore_permissions=True)
	for field in sync:
		if frappe.db.get_value(doctype, name, field) != values[field]:
			frappe.db.set_value(doctype, name, field, values[field])
	return name


def _purchase_managers() -> list[str]:
	users = frappe.get_all(
		"Has Role", filters={"role": "Purchase Manager", "parenttype": "User", "parent": ["not in", ["Administrator"]]}, pluck="parent"
	)
	enabled = frappe.get_all("User", filters={"name": ["in", users or [""]], "enabled": 1}, pluck="name", order_by="name asc")
	return enabled[:2] or ["Administrator"]
