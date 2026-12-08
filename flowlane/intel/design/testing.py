"""Shared helpers for Designer tests: dedicated test companies, so tests never touch real demo designs."""

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.design.generate import _existing_map, generate_tobe
from flowlane.intel.design.guard import intel_write

CYCLE = "P2P"
TEST_COMPANY = "_Test Intel Co"
TEST_COMPANY_2 = "_Test Intel Co 2"
TEST_COMPANIES = (TEST_COMPANY, TEST_COMPANY_2)
PURGE_FLAG = "intel_register_purge"
MAP_CHILDREN = ("Intel Output Item", "Intel Integration", "Intel Migration Entity", "Intel Setting Choice", "Intel UAT Run", "Intel Build Artefact", "Intel Acceptance Test", "Intel Gap", "Intel Requirement", "Intel Rule", "Intel Role Matrix Row", "Intel Scope Item", "Intel Context Item", "Intel Decision", "Flowlane Map Step")


def ensure_test_company(name: str = TEST_COMPANY, abbr: str = "TIC") -> str:
	"""Create (once, committed) a dedicated test company; safe to call repeatedly."""
	if not frappe.db.exists("Company", name):
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": name,
				"abbr": abbr,
				"default_currency": "INR",
				"country": "India",
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()
	return name


def delete_maps(maps: list[str]) -> None:
	"""Delete the given maps with their register, gaps, rules, role rows, scope items and steps (purge flag: the only way
	a requirement or an element with an ID is ever deleted)."""
	previous = frappe.flags.get(PURGE_FLAG)
	frappe.flags[PURGE_FLAG] = True
	try:
		with intel_write():
			for doctype in MAP_CHILDREN:
				if not frappe.db.table_exists(doctype):
					continue
				for name in frappe.get_all(doctype, filters={"process_map": ["in", maps]}, pluck="name"):
					frappe.delete_doc(doctype, name, force=True, ignore_missing=True)
			for name in maps:
				frappe.delete_doc("Flowlane Process Map", name, force=True, ignore_missing=True)
	finally:
		frappe.flags[PURGE_FLAG] = previous


def company_maps(cycle: str = CYCLE) -> list[str]:
	return frappe.get_all(
		"Flowlane Process Map", filters={"intel_cycle": cycle, "intel_company": ["in", TEST_COMPANIES]}, pluck="name"
	)


class IntelDesignTestCase(IntegrationTestCase):
	"""Base: `make_design()` returns a freshly generated map in a test company; cleanup removes only test-company maps."""

	def make_design(self, company: str = TEST_COMPANY, variants: list[str] | None = None) -> str:
		for name in TEST_COMPANIES:
			ensure_test_company(name, "TIC" if name == TEST_COMPANY else "TIC2")
		if not getattr(self, "_cleanup_registered", False):
			self.addCleanup(self.cleanup_designs)
			self._cleanup_registered = True
		delete_maps(company_maps())  # leftovers of a crashed earlier run, test companies only
		self.assertIsNone(_existing_map(CYCLE, company), "test scope must start empty")
		name = generate_tobe(CYCLE, company, variants)
		self.assertEqual(frappe.db.get_value("Flowlane Process Map", name, "intel_company"), company)
		return name

	def cleanup_designs(self) -> None:
		frappe.set_user("Administrator")
		frappe.db.rollback()
		delete_maps(company_maps())
		frappe.db.commit()


def custom_field_row(test, dt: str, fieldname: str, **values) -> str:
	"""A Custom Field record without its column (I4): `db_insert` writes only the row, so no DDL runs and nothing commits;
	the meta sees the field. The test's cleanup deletes the row and clears the meta cache. Tests never insert Custom
	Fields, DocTypes or Property Setters through `insert()` (guarded by test_no_ddl)."""
	name = f"{dt}-{fieldname}"
	doc = frappe.get_doc({"doctype": "Custom Field", "name": name, "dt": dt, "fieldname": fieldname, "fieldtype": "Data", "label": fieldname, "is_system_generated": 0, **values})
	doc.creation = doc.modified = frappe.utils.now()
	doc.owner = doc.modified_by = frappe.session.user
	doc.db_insert()
	frappe.clear_cache(doctype=dt)

	def drop():
		frappe.db.delete("Custom Field", {"name": name})
		frappe.clear_cache(doctype=dt)

	test.addCleanup(drop)
	return name

