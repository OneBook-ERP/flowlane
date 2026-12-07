"""Test helpers for the requirement register (no commits)."""

import frappe

from flowlane.intel.design.testing import TEST_COMPANY, TEST_COMPANY_2

TEST_CODES = {TEST_COMPANY: "TIC", TEST_COMPANY_2: "TIC2"}


def set_client_codes(codes: dict | None = None) -> None:
	"""Give the test companies their client codes (TIC, TIC2) in Intel Settings, keeping every other company's row."""
	codes = TEST_CODES if codes is None else codes
	settings = frappe.get_single("Intel Settings")
	rows = [r for r in settings.client_codes if r.company not in codes]
	settings.set("client_codes", [{"company": r.company, "client_code": r.client_code} for r in rows])
	for company, code in codes.items():
		settings.append("client_codes", {"company": company, "client_code": code})
	settings.save(ignore_permissions=True)
