"""Public smoke tests for data subject export scoping."""

from __future__ import annotations

import pytest

from dsrexp import check_residual, collect, filter_scope


def _record(**overrides):
    record = {
        "id": "r1",
        "subject_id": "alice",
        "category": "profile",
        "ts": 100,
        "data": {"note": "ok"},
    }
    record.update(overrides)
    return record


def test_linked_subject_fields_are_collected() -> None:
    store = {
        "name": "orders",
        "subject_fields": ["subject_id", "data.owner"],
        "pages": [[_record(id="r1", subject_id="bob", data={"owner": "alice"})]],
    }
    assert [record["id"] for record in collect("alice", [store])] == ["r1"]


def test_scope_negation_removes_a_category() -> None:
    records = [
        _record(id="r1", category="profile"),
        _record(id="r2", category="marketing"),
    ]
    kept = filter_scope(records, {"categories": ["profile", "!marketing"]})
    assert [record["id"] for record in kept] == ["r1"]


def test_time_window_includes_the_since_instant() -> None:
    records = [_record(id="r1", ts=100), _record(id="r2", ts=101)]
    kept = filter_scope(records, {"categories": ["all"], "since": 100, "until": 101})
    assert [record["id"] for record in kept] == ["r1", "r2"]


def test_residual_check_matches_whole_values_only() -> None:
    records = [{"id": "r1", "data": {"note": "alice-2"}}]
    assert check_residual(records, "alice") == []


def test_empty_export_is_reported_as_an_error() -> None:
    store = {"name": "crm", "pages": [[_record(subject_id="bob")]]}
    with pytest.raises(ValueError) as exc:
        collect("alice", [store])
    assert str(exc.value) == "empty-result"