"""Data subject export collection, scoping, redaction and residual checks.

Stores hand out records page by page.  An export collects every record that
references the data subject, narrows it to the requested scope, replaces the
personal data of other people, and finally reports whether any record still
carries the subject identifier.  Nothing here reads a clock or the file
system.
"""

from __future__ import annotations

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


def _deep_clean(node):
    """Copy ``node`` recursively, dropping internal keys at every level."""
    if isinstance(node, dict):
        return {
            key: _deep_clean(value)
            for key, value in node.items()
            if not _is_internal(key)
        }
    if isinstance(node, (list, tuple)):
        return [_deep_clean(item) for item in node]
    return node


def _extend(target, value):
    if isinstance(value, (list, tuple)):
        target.extend(value)
    else:
        target.append(value)


def _values_at(record, path):
    """Return every value reachable through a dotted path.

    Lists and tuples are flattened element by element, including when the
    final segment of the path points at an array.
    """
    current = [record]
    for part in path.split("."):
        found = []
        for node in current:
            if isinstance(node, dict):
                if part in node:
                    _extend(found, node[part])
            elif isinstance(node, (list, tuple)):
                for item in node:
                    if isinstance(item, dict) and part in item:
                        _extend(found, item[part])
        current = found
    return current


def _matches(record, fields, target):
    """True if any declared match field holds ``target`` exactly."""
    for path in fields:
        for value in _values_at(record, path):
            if isinstance(value, str) and value.strip() == target:
                return True
    return False


def collect(subject, stores):
    """Return the exported records that reference ``subject``.

    Raises ``ValueError("empty-result")`` when no record matches.
    """
    if not isinstance(subject, str) or not subject.strip():
        raise ValueError(ERR_INVALID)
    target = subject.strip()
    if not isinstance(stores, (list, tuple)):
        raise ValueError(ERR_INVALID)
    exported = []
    seen_by_store = {}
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
        fields = store.get("subject_fields")
        if fields is None:
            fields = ["subject_id"]
        if not isinstance(fields, (list, tuple)) or not fields:
            raise ValueError(ERR_INVALID)
        for path in fields:
            if not isinstance(path, str) or not path:
                raise ValueError(ERR_INVALID)
        seen = seen_by_store.setdefault(store_name, set())
        for page in pages:
            if not isinstance(page, (list, tuple)):
                raise ValueError(ERR_INVALID)
            for record in page:
                if not isinstance(record, dict) or "id" not in record:
                    raise ValueError(ERR_INVALID)
                if not _matches(record, fields, target):
                    continue
                reference = str(record["id"])
                if reference in seen:
                    continue
                seen.add(reference)
                item = _deep_clean(record)
                item["store"] = store_name
                exported.append(item)
    if not exported:
        raise ValueError(ERR_EMPTY)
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
            excluded.add(text[1:].strip())
        else:
            included.add(text)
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
        if since is not None and stamp < since:
            continue
        if until is not None and stamp > until:
            continue
        out.append(record)
    return out


def _redact(node):
    """Rebuild ``node`` with every scalar leaf replaced by the marker."""
    if isinstance(node, dict):
        return {key: _redact(value) for key, value in node.items()}
    if isinstance(node, (list, tuple)):
        return [_redact(item) for item in node]
    return _MARKER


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
        if third is not None:
            if not isinstance(third, (dict, list, tuple)):
                raise ValueError(ERR_THIRD)
            item["third_party"] = _redact(third)
        out.append(item)
    return out


def _contains(node, target):
    """Recursive exact-match search over map keys/values and array elements."""
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(key, str) and key.strip() == target:
                return True
            if _contains(value, target):
                return True
        return False
    if isinstance(node, (list, tuple)):
        return any(_contains(item, target) for item in node)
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
        if not _contains(record, target):
            continue
        store = record.get("store")
        identifier = str(record.get("id", ""))
        if isinstance(store, str) and store.strip():
            hits.append(store.strip() + "/" + identifier)
        else:
            hits.append(identifier)
    return hits


def _run_request(item):
    if not isinstance(item, dict):
        raise ValueError(ERR_INVALID)
    for field in ("subject", "stores", "scope"):
        if field not in item:
            raise ValueError(ERR_INVALID)
    collected = collect(item["subject"], item["stores"])
    scoped = filter_scope(collected, item["scope"])
    return redact_third_party(scoped)


def batch_export(items):
    """Run independent export requests and return one result per request.

    A failing request (including an empty result) yields an empty list for
    that entry only; every other request is unaffected and no pagination
    state leaks between requests.
    """
    if not isinstance(items, (list, tuple)):
        raise ValueError(ERR_INVALID)
    results = []
    for item in items:
        try:
            results.append(_run_request(item))
        except ValueError:
            results.append([])
    return results
