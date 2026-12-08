"""OneBook Standard Catalog (Plan 13 Task 1): versioned per ERPNext major, curated P2P / O2C variants (descriptive only)."""

import json
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from flowlane.intel.catalog import onebook
from flowlane.intel.signoff import snapshot, stages
from flowlane.intel.signoff.snapshot import build_snapshot, content_hash, lane_hashes
from flowlane.intel.signoff.test_stages import StageTestCase

CURATED = ("P2P", "O2C")


class TestOneBookCatalog(IntegrationTestCase):
	def test_catalog_version_seeded_once(self):
		seed = onebook.seed_catalog()
		onebook.ensure_onebook_catalog()
		onebook.ensure_onebook_catalog()
		self.assertEqual(frappe.db.count("Intel Catalog Version", {"version": seed["version"]}), 1)
		row = frappe.get_doc("Intel Catalog Version", seed["version"])
		self.assertEqual((row.erpnext_major, row.status), (seed["erpnext_major"], "Released"))
		self.assertEqual(row.cycles, "P2P, O2C")
		info = onebook.catalog_info()
		self.assertEqual((info["version"], info["erpnext_major"], info["match"]), (seed["version"], 16, True))
		self.assertEqual(info["site_major"], int(frappe.get_attr("erpnext.__version__").split(".")[0]))

	def test_curated_fields_only_steps_untouched(self):
		def steps():
			return frappe.get_all("Intel Variant Step", filters={"parenttype": "Intel Variant"}, fields=["*"], order_by="name asc")

		def transitions():
			return frappe.get_all("Intel Transition", fields=["name", "from_doctype", "to_doctype", "kind", "active", "modified"], order_by="name asc")

		before_steps, before_tr = steps(), transitions()
		frappe.db.set_value("Intel Variant", "P2P-Skip receipt", "when_to_use", "stale", update_modified=False)
		result = onebook.ensure_onebook_catalog()
		self.assertEqual(steps(), before_steps)
		self.assertEqual(transitions(), before_tr)
		self.assertEqual(result["variants"], 23)  # P2P 13 + O2C 10, all seeded variants
		for cycle in CURATED:
			rows = frappe.get_all("Intel Variant", filters={"cycle": cycle}, fields=["variant_name", "curated", "when_to_use", "recommendation", "catalog_version"])
			self.assertTrue(rows)
			self.assertTrue(all(r.curated and r.when_to_use and r.recommendation and r.catalog_version == result["version"] for r in rows), rows)
		skip = frappe.db.get_value("Intel Variant", "P2P-Skip receipt", ["recommendation", "when_to_use"], as_dict=True)
		self.assertEqual(skip.recommendation, "Discouraged")
		self.assertIn("Control lost", skip.when_to_use)
		self.assertEqual(frappe.db.get_value("Intel Variant", "P2P-Standard", "recommendation"), "Recommended")
		self.assertFalse(frappe.db.get_value("Intel Variant", "MFG-Standard", "curated"))
		codes = frappe.get_all("Intel Catalog Step", filters={"cycle": ["in", CURATED], "client_specific": 0}, pluck="catalog_version")
		self.assertTrue(codes and all(c == result["version"] for c in codes))

	def test_curated_variant_missing_is_skipped(self):
		rows = [{"cycle": "P2P", "variant_name": "No such path", "recommendation": "Supported", "when_to_use": "x"}]
		out = onebook.curate_variants(rows, "16.1")
		self.assertEqual(out["count"], 0)
		self.assertIn("P2P-No such path", " ".join(out["skipped"]))

	def test_major_mismatch_note(self):
		frappe.db.set_value("Intel Variant", "P2P-Standard", "when_to_use", "untouched", update_modified=False)
		with mock.patch.object(onebook, "site_major", return_value=15):
			info = onebook.catalog_info()
			self.assertFalse(info["match"])
			self.assertEqual(info["site_major"], 15)
			self.assertIn("this site runs 15", info["note"])
			result = onebook.ensure_onebook_catalog()
		self.assertEqual(result["variants"], 0)
		self.assertTrue(any("ERPNext 15" in s or "runs 15" in s for s in result["skipped"]))
		self.assertEqual(frappe.db.get_value("Intel Variant", "P2P-Standard", "when_to_use"), "untouched")

	def test_older_schemas_unchanged(self):
		"""Every stored pack re-hashes to its content_hash and lane hashes."""
		packs = frappe.get_all("Intel Signed Pack", fields=["name", "snapshot", "content_hash", "lane_hashes"])
		self.assertTrue(packs)
		for p in packs:
			stored = json.loads(p.snapshot)
			self.assertEqual(content_hash(stored), p.content_hash, p.name)
			if p.lane_hashes:
				self.assertEqual(lane_hashes(stored), json.loads(p.lane_hashes), p.name)


class TestCatalogInPacks(StageTestCase):
	def test_pack_records_catalog_version(self):
		onebook.ensure_onebook_catalog()
		version = onebook.seed_catalog()["version"]
		self.assertEqual(frappe.db.get_value("Flowlane Process Map", self.map, "intel_catalog_version"), version)
		self.assertEqual(snapshot.SNAPSHOT_SCHEMA, 5)  # Plan 13 Task 5: schema 5 is the default
		name = self.signed("A")
		stored = json.loads(frappe.db.get_value("Intel Signed Pack", name, "snapshot"))
		self.assertEqual(stored["schema"], 5)
		self.assertEqual(stored["catalog"], {"version": version, "erpnext_major": 16})
		self.assertEqual(snapshot.lane_slices(stored)["Overall"]["catalog"], stored["catalog"])
		# a later catalog release does not move a signed design: it keeps the version it was built on
		frappe.get_doc({"doctype": "Intel Catalog Version", "version": "16.99", "erpnext_major": 16, "status": "Released"}).insert()
		with mock.patch.object(onebook, "seed_catalog", return_value={"version": "16.99", "erpnext_major": 16, "cycles": ["P2P", "O2C"]}):
			self.assertEqual(content_hash(build_snapshot(self.map, schema=5)), frappe.db.get_value("Intel Signed Pack", name, "content_hash"))
		self.assertEqual(json.loads(frappe.db.get_value("Intel Signed Pack", name, "snapshot"))["catalog"]["version"], version)
		self.assertNotIn("catalog", build_snapshot(self.map, schema=4))
		# loading the 16.99 catalog (M12) leaves the design on 16.1 and its A current
		seed = {**onebook.seed_catalog(), "version": "16.99"}
		with mock.patch.object(onebook, "seed_catalog", return_value=seed):
			onebook.ensure_onebook_catalog()
		self.assertEqual(frappe.db.get_value("Flowlane Process Map", self.map, "intel_catalog_version"), version)
		self.assertEqual(stages.current_a_pack(self.map), name)

	def test_unstamped_design_never_stamped_later(self):
		"""I3: a design signed with no catalog version keeps rebuilding after a catalog load (no backfill on migrate)."""
		frappe.db.set_value("Flowlane Process Map", self.map, "intel_catalog_version", None, update_modified=False)
		name = self.signed("A")
		self.assertEqual(json.loads(frappe.db.get_value("Intel Signed Pack", name, "snapshot"))["catalog"], {"version": None, "erpnext_major": None})
		onebook.ensure_onebook_catalog()
		self.assertIsNone(frappe.db.get_value("Flowlane Process Map", self.map, "intel_catalog_version"))
		self.assertEqual(stages.current_a_pack(self.map), name)

	def test_design_without_matching_catalog_signs_sentinel(self):
		"""I3: generated while no catalog matches the site, a design records `none:<major>` and signs it explicitly."""
		with mock.patch.object(onebook, "site_major", return_value=17):
			self.assertEqual(onebook.current_version(), "none:17")
		frappe.db.set_value("Flowlane Process Map", self.map, "intel_catalog_version", "none:17", update_modified=False)
		self.assertEqual(onebook.design_catalog(self.map), {"version": "no catalog for ERPNext 17", "erpnext_major": 17})
		info = onebook.design_info(self.map)  # N-m6: a matching catalog does not make it curated
		self.assertFalse(info["curated"])
		self.assertIn("Built before OneBook catalog", info["note"])
		name = self.signed("A")
		onebook.ensure_onebook_catalog()  # a matching catalog arrives: the design keeps what it signed
		self.assertEqual(frappe.db.get_value("Flowlane Process Map", self.map, "intel_catalog_version"), "none:17")
		self.assertEqual(stages.current_a_pack(self.map), name)

	def test_catalog_version_protected(self):
		"""I3: the version is signed in A, so only generate / clone (the intel write flag) set it."""
		doc = frappe.get_doc("Flowlane Process Map", self.map)
		doc.intel_catalog_version = "16.99"
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)
