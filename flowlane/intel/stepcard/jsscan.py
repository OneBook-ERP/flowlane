"""JavaScript of a step: form JS on disk, `doctype_js` hooks and Client Scripts, parsed by acorn in node (R58).

`js_scan.cjs` is our scanner; the scanned code is only parsed, never run. One node process per card scans every
source. No node or no acorn: the JS sections stay empty and the card says why.
"""

import glob
import json
import os
import shutil
import subprocess

import frappe

from flowlane.intel.stepcard import origin
from flowlane.intel.stepcard.origin import compact

SCRIPT = os.path.join(os.path.dirname(__file__), "js_scan.cjs")
TIMEOUT = 20
NODE_FALLBACKS = ("/usr/bin/node", "/usr/local/bin/node")
NVM_GLOB = os.path.join("versions", "node", "*", "bin", "node")


def find_node() -> str | None:
	"""Site config `flowlane_node_path` (set by whoever runs the bench, never from the UI), PATH, /usr/bin and
	/usr/local/bin, nvm (newest version), then the bench's node_modules/.bin. Workers under supervisor or systemd often
	lack the nvm PATH. A candidate is used only if it is really node (R59d)."""
	return next((c for c in _node_candidates() if c and is_node(c)), None)


_CHECKED: dict = {}


def is_node(path: str) -> bool:
	"""Its real file is named node… and `--version` answers v<digits>; checked once per path and mtime."""
	try:
		real = os.path.realpath(path)
		if not os.path.isfile(real) or not os.access(real, os.X_OK) or not os.path.basename(real).startswith("node"):
			return False
		key = (real, os.path.getmtime(real))
		if key not in _CHECKED:
			done = subprocess.run([real, "--version"], capture_output=True, text=True, timeout=5, check=False, env={"PATH": "/usr/bin:/bin"})
			out = done.stdout.strip()
			_CHECKED[key] = done.returncode == 0 and out.startswith("v") and out[1:2].isdigit()
		return _CHECKED[key]
	except (OSError, subprocess.SubprocessError):
		return False


def _node_candidates():
	yield frappe.conf.get("flowlane_node_path")
	yield shutil.which("node")
	yield from NODE_FALLBACKS
	yield from nvm_nodes()
	yield os.path.join(_bench_root(), "node_modules", ".bin", "node")


def nvm_nodes(home: str | None = None) -> list[str]:
	"""node binaries of nvm installs, newest version first ($NVM_DIR, then ~/.nvm)."""
	roots = [os.environ.get("NVM_DIR"), os.path.join(home or os.path.expanduser("~"), ".nvm")]
	found = []
	for root in dict.fromkeys(r for r in roots if r):
		found += glob.glob(os.path.join(root, NVM_GLOB))
	return sorted(set(found), key=_version_key, reverse=True)


def _version_key(path: str) -> tuple:
	version = os.path.basename(os.path.dirname(os.path.dirname(path))).lstrip("v")
	return tuple(int(p) if p.isdigit() else 0 for p in version.split("."))


def _bench_root() -> str:
	return os.path.dirname(os.path.dirname(os.path.dirname(frappe.get_app_path("frappe"))))


def find_acorn(node: str | None = None) -> str | None:
	"""acorn from Flowlane's frontend, Frappe's or the bench's node_modules, else the global modules beside node."""
	candidates = [
		os.path.join(os.path.dirname(frappe.get_app_path("flowlane")), "frontend", "node_modules", "acorn"),
		os.path.join(os.path.dirname(frappe.get_app_path("frappe")), "node_modules", "acorn"),
		os.path.join(_bench_root(), "node_modules", "acorn"),
	]
	if node:
		prefix = os.path.dirname(os.path.dirname(os.path.realpath(node)))
		candidates.append(os.path.join(prefix, "lib", "node_modules", "acorn"))
	candidates += ["/usr/lib/node_modules/acorn", "/usr/local/lib/node_modules/acorn"]
	return next((c for c in candidates if os.path.isfile(os.path.join(c, "package.json"))), None)


class ParserUnavailable(Exception):
	pass


def scan_sources(sources: list[dict]) -> dict:
	"""{key: {ok, error, buttons, dynamic, handlers, throws}} for [{key, code}]."""
	if not sources:
		return {}
	node = find_node()
	acorn = find_acorn(node)
	if not node or not acorn:
		raise ParserUnavailable("node not found" if not node else "acorn not found")
	done = subprocess.run(
		[os.path.realpath(node), SCRIPT, acorn],
		input=json.dumps({"sources": sources}),
		capture_output=True,
		text=True,
		timeout=TIMEOUT,
		check=False,
		env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")},  # no NODE_OPTIONS or other pre-load hooks (M13)
	)
	if done.returncode:
		raise ParserUnavailable(done.stderr.strip().splitlines()[-1] if done.stderr.strip() else "node failed")
	return json.loads(done.stdout or "{}")


def js_sources(doctype: str, json_path: str | None) -> list[dict]:
	"""[{key, code, origin, source, kind}] — form JS beside the DocType JSON, `doctype_js` of every app, Client Scripts."""
	out = []
	paths = []
	if json_path:
		paths.append(json_path[: -len(".json")] + ".js")
	for app in frappe.get_installed_apps():
		for rel in (frappe.get_hooks("doctype_js", default={}, app_name=app) or {}).get(doctype, []) or []:
			paths.append(frappe.get_app_path(app, *rel.strip("/").split("/")))
	for path in dict.fromkeys(paths):
		code = _read(path)
		if code is not None:
			out.append(
				{
					"key": f"file:{origin.relative(path)}",
					"code": code,
					"kind": "Form JS",
					"origin": origin.app_tag(origin.app_of_file(path)),
					"path": path,
				}
			)
	for row in frappe.get_all(
		"Client Script",
		filters={"dt": doctype},
		fields=["name", "enabled", "script", "view", "module", "modified"],
		order_by="name asc",
	):
		out.append(
			{
				"key": f"client_script:{row.name}",
				"code": row.script or "",
				"kind": "Client Script",
				"origin": origin.record_tag(row.module, False),
				"record": origin.record_source("Client Script", row.name, row.modified),
				"view": row.view,
				"disabled": not row.enabled,
			}
		)
	return out


def _read(path: str) -> str | None:
	origin.note_file(path)
	try:
		with open(path, encoding="utf-8") as f:
			return f.read()
	except (OSError, UnicodeDecodeError):
		return None


def js_items(doctype: str, json_path: str | None) -> dict:
	"""{buttons, dynamic, handlers, rules, scripts, notes} of the step's JavaScript."""
	sources = js_sources(doctype, json_path)
	out = {"buttons": [], "dynamic": [], "handlers": [], "rules": [], "scripts": [], "notes": []}
	for src in sources:
		if src.get("disabled"):  # listed and flagged (R65), never read for items: it does not run
			out["scripts"].append(_script_item(src))
	sources = [s for s in sources if not s.get("disabled")]
	try:
		results = scan_sources([{"key": s["key"], "code": s["code"]} for s in sources])
	except (ParserUnavailable, subprocess.TimeoutExpired, OSError, ValueError) as e:
		out["notes"].append(f"JavaScript not read: parser unavailable ({e})")
		return out
	for src in sources:
		result = results.get(src["key"]) or {"ok": False, "error": "no result"}
		if src["kind"] == "Client Script":
			out["scripts"].append(_script_item(src))
		if not result.get("ok"):
			out["notes"].append(f"{src['key']} does not parse: {result.get('error')}")
			continue
		_add_items(out, doctype, src, result)
	_link_transitions(out["buttons"], doctype)
	return out


def _script_item(src: dict) -> dict:
	return compact(
		{
			"key": src["key"],
			"name": src["record"]["name"],
			"view": src["view"],
			"disabled": src.get("disabled"),
			"origin": src["origin"],
			"source": src["record"],
		}
	)


def _source(src: dict, line: int) -> dict:
	if src.get("path"):
		return origin.file_source(src["path"], line)
	return {**src["record"], "line": line}


def _add_items(out: dict, doctype: str, src: dict, result: dict) -> None:
	tag = src["origin"]
	for b in result.get("buttons", []):
		out["buttons"].append(
			compact(
				{
					"key": f"button:{src['key']}:{b['line']}",
					"label": b["label"],
					"group": b.get("group"),
					"condition": b.get("condition"),
					"targets": b.get("targets", []),
					"script_kind": src["kind"],
					"origin": tag,
					"source": _source(src, b["line"]),
				}
			)
		)
	for d in result.get("dynamic", []):
		out["dynamic"].append(
			compact(
				{
					"key": f"dynamic:{src['key']}:{d['line']}:{d['action']}",
					**{k: d.get(k) for k in ("action", "fields", "table", "property", "value", "handler")},
					"origin": tag,
					"source": _source(src, d["line"]),
				}
			)
		)
	for h in result.get("handlers", []):
		out["handlers"].append(
			compact(
				{
					"key": f"handler:{src['key']}:{h['line']}",
					"doctype": h["doctype"],
					"events": h["events"],
					"origin": tag,
					"source": _source(src, h["line"]),
				}
			)
		)
	for t in result.get("throws", []):
		out["rules"].append(
			compact(
				{
					"key": f"rule:{src['key']}:{t['line']}",
					"kind": src["kind"],
					"rule_kind": "throw",
					"method": t.get("handler"),
					"events": [t["handler"]] if t.get("handler") else [],
					"condition": t.get("condition"),
					"message": t.get("message"),
					"origin": tag,
					"source": _source(src, t["line"]),
				}
			)
		)


def _link_transitions(buttons: list[dict], doctype: str) -> None:
	"""A button whose handler reaches a mapper method links the Intel Transition with that method; a button that opens a
	new document names the DocType."""
	methods = {t["method"] for b in buttons for t in b.get("targets", []) if t.get("method")}
	rows = (
		frappe.get_all(
			"Intel Transition",
			filters={"active": 1, "method": ["in", sorted(methods)]},
			fields=["name", "from_doctype", "to_doctype", "kind", "method"],
			order_by="name asc",
		)
		if methods
		else []
	)
	by_method: dict = {}
	for r in rows:
		by_method.setdefault(r.method, []).append(r)
	for b in buttons:
		links = []
		for t in b.get("targets", []):
			for r in by_method.get(t.get("method"), []):
				links.append(
					{
						"transition": r.name,
						"from": r.from_doctype,
						"to": r.to_doctype,
						"kind": r.kind,
						"direction": "out" if r.from_doctype == doctype else "in" if r.to_doctype == doctype else "other",
					}
				)
			if t.get("doctype") and t["doctype"] != doctype:
				links.append({"to": t["doctype"], "kind": t["kind"], "direction": "out"})
		if links:
			b["transitions"] = sorted(links, key=lambda x: (x.get("transition") or "", x["to"], x["kind"] or ""))
