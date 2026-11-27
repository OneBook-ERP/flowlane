import hashlib

from frappe.utils import get_datetime


def fingerprint(*parts) -> str:
	"""sha1 of the natural key; datetimes are normalised so equal instants hash equal."""
	norm = []
	for p in parts:
		if p is None:
			norm.append("")
		elif hasattr(p, "isoformat") or (isinstance(p, str) and len(p) >= 10 and p[4:5] == "-" and p[7:8] == "-"):
			norm.append(str(get_datetime(p)))
		else:
			norm.append(str(p))
	return hashlib.sha1("\x1f".join(norm).encode()).hexdigest()
