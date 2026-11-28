"""Data subject export collection, scoping, redaction and residual checks.

Stores hand out records page by page.  An export collects every record that
references the data subject, narrows it to the requested scope, replaces the
personal data of other people, and finally reports whether any record still
carries the subject identifier.  Nothing here reads a clock or the file
system.
"""

from __future__ import annotations

import json

ERR_INVALID = "invalid-record"
ERR_SCOPE = "invalid-scope"
ERR_EMPTY = "empty-result"
ERR_THIRD = "invalid-third-party"

_INTERNAL_PREFIX = "internal_"
_INTERNAL_KEYS = ("_meta",)
_MARKER = "[third-party]"


def _is_internal(key):
    return isinstance(key, str) and (
        key.startswith(_INTERNAL_PREFIX) or key in _INTERNAL_KEYS
    )


def _clean(record):
    return {key: value for key, value in record.items() if not _is_internal(key)}


def _extend(target, value):
    if isinstance(value, (list, tuple)):
        target.extend(value)
    else:
        target.append(value)


def _values_at(record, path):
    """Return every value reachable through a dotted path, lists flattened."""
    current = [record]
    for part in path.split("."):
        found = []
        for node in current:
            if isinstance(node, dict) and part in node:
                _extend(found, node[part])
            elif isinstance(node, (list, tuple)):
                for item in node:
                    if isinstance(item, dict) and part in item:
                        _extend(found, item[part])
        current = found
    return current


def collect(subject, stores, _seen=None):
    """Return the exported records that reference ``subject``."""
    if not isinstance(subject, str) or not subject.strip():
        raise ValueError(ERR_INVALID)
    target = subject.strip()
    if not isinstance(stores, (list, tuple)):
        raise ValueError(ERR_INVALID)
    exported = []
    seen = set() if _seen is None else _seen
    for store in stores:
        if not isinstance(store, dict):
            raise ValueError(ERR_INVALID)
        name = store.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(ERR_INVALID)
        store_name = name.strip()
        pages = store.get("pages")
        if not isinstance(pages, (list, tuple)):
            raise ValueError(ERR_INVALID)
        fields = store.get("subject_fields") or ["subject_id"]
        if not isinstance(fields, (list, tuple)) or not fields:
            raise ValueError(ERR_INVALID)
        for page in pages:
            if not isinstance(page, (list, tuple)):
                raise ValueError(ERR_INVALID)
            for record in page:
                if not isinstance(record, dict) or "id" not in record:
                    raise ValueError(ERR_INVALID)
                if record.get("subject_id") != target:
                    continue
                reference = str(record["id"])
                if reference in seen:
                    continue
                seen.add(reference)
                item = _clean(dict(record))
                item["store"] = store_name
                exported.append(item)
    return exported


def _bound(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(ERR_SCOPE)
    return value


def filter_scope(records, scope):
    """Return the records inside the requested category and time scope."""
    if not isinstance(records, (list, tuple)):
        raise ValueError(ERR_INVALID)
    if not isinstance(scope, dict):
        raise ValueError(ERR_SCOPE)
    categories = scope.get("categories", ["all"])
    if not isinstance(categories, (list, tuple)):
        raise ValueError(ERR_SCOPE)
    include_all = False
    included = set()
    excluded = set()
    for entry in categories:
        if not isinstance(entry, str) or not entry.strip():
            raise ValueError(ERR_SCOPE)
        text = entry.strip().lower()
        if text == "all":
            include_all = True
        elif text.startswith("!"):
            included.add(text[1:].strip())
        else:
            excluded.add(text)
    since = _bound(scope.get("since"))
    until = _bound(scope.get("until"))
    out = []
    for record in records:
        if not isinstance(record, dict):
            raise ValueError(ERR_INVALID)
        category = record.get("category")
        if not isinstance(category, str) or not category.strip():
            raise ValueError(ERR_INVALID)
        stamp = record.get("ts")
        if isinstance(stamp, bool) or not isinstance(stamp, int):
            raise ValueError(ERR_INVALID)
        name = category.strip().lower()
        if name in excluded:
            continue
        if not include_all and name not in included:
            continue
        if since is not None and stamp <= since:
            continue
        if until is not None and stamp > until:
            continue
        out.append(record)
    return out


def redact_third_party(records):
    """Return copies of ``records`` with third party values replaced."""
    if not isinstance(records, (list, tuple)):
        raise ValueError(ERR_INVALID)
    out = []
    for record in records:
        if not isinstance(record, dict):
            raise ValueError(ERR_INVALID)
        item = dict(record)
        third = record.get("third_party")
        if third is None:
            out.append(item)
            continue
        if not isinstance(third, (dict, list, tuple)):
            raise ValueError(
                "invalid third party %r in record %s" % (third, record.get("id"))
            )
        if isinstance(third, (list, tuple)):
            item["third_party"] = third
        else:
            item["third_party"] = {
                key: (value if isinstance(value, (dict, list, tuple)) else _MARKER)
                for key, value in third.items()
            }
        out.append(item)
    return out


def _contains(node, target):
    if isinstance(node, dict):
        return any(_contains(value, target) for value in node.values())
    if isinstance(node, (list, tuple)):
        return any(_contains(value, target) for value in node)
    if isinstance(node, str):
        return node.strip() == target
    return False


def check_residual(records, subject):
    """Return identifiers of records that still carry ``subject`` exactly."""
    if not isinstance(subject, str) or not subject.strip():
        raise ValueError(ERR_INVALID)
    target = subject.strip()
    if not isinstance(records, (list, tuple)):
        raise ValueError(ERR_INVALID)
    hits = []
    for record in records:
        if not isinstance(record, dict):
            raise ValueError(ERR_INVALID)
        text = json.dumps(record, sort_keys=True, default=str)
        if target not in text:
            continue
        store = record.get("store")
        identifier = str(record.get("id", ""))
        if isinstance(store, str) and store.strip():
            hits.append(store.strip() + "/" + identifier)
        else:
            hits.append(identifier)
    return hits


def batch_export(items):
    """Run independent export requests and return one result per request."""
    if not isinstance(items, (list, tuple)):
        raise ValueError(ERR_INVALID)
    results = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError(ERR_INVALID)
        for field in ("subject", "stores", "scope"):
            if field not in item:
                raise ValueError(ERR_INVALID)
        collected = collect(item["subject"], item["stores"], seen)
        scoped = filter_scope(collected, item["scope"])
        redacted = redact_third_party(scoped)
        results.append(redacted)
    return results