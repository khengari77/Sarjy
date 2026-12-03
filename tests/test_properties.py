import pytest
from app.domain.context import ContextCandidate, compile_turn_context
from app.domain.sessions import admission_error
from app.services.weather import WeatherError, select_location
from hypothesis import given
from hypothesis import strategies as st


@given(
    st.lists(st.uuids().map(str), unique=True, max_size=30),
    st.sets(st.uuids().map(str), max_size=30),
)
def test_visibility_and_compilation_are_pure(ids, excluded):
    history = tuple(ContextCandidate(id, "user", f"Fact {id}", "history") for id in ids)
    before = tuple(history)
    result = compile_turn_context(revision=0, instructions="Rules", history=history, excluded_ids=frozenset(excluded))
    assert (set(result.included_ids) - {"system"}).isdisjoint(excluded)
    assert history == before
    assert result == compile_turn_context(
        revision=0, instructions="Rules", history=history, excluded_ids=frozenset(excluded)
    )


def test_ambiguous_location_requires_clarification():
    with pytest.raises(WeatherError, match="AMBIGUOUS_LOCATION"):
        select_location([{"name": "Tripoli", "country_code": "LY"}, {"name": "Tripoli", "country_code": "LB"}])
    assert select_location([{"country_code": "LY"}, {"country_code": "LB"}], "LY") == {"country_code": "LY"}


@given(st.lists(st.text(max_size=100), max_size=30), st.integers(min_value=0, max_value=2000))
def test_budget_preserves_protected_rules_and_newest_fitting_input(texts, budget):
    history = tuple(ContextCandidate(str(i), "user", text, "history") for i, text in enumerate(texts))
    result = compile_turn_context(revision=0, instructions="Protected", history=history, max_chars=budget)
    assert result.messages[0]["content"] == "Protected"
    assert sum(len(message["content"]) for message in result.messages) <= max(budget, len("Protected"))


@given(st.lists(st.text(), max_size=40), st.text())
def test_no_system_wide_cap_always_admits_a_new_owner(active, owner):
    """MAX_CONCURRENT_CALLS=0: any number of other calls never blocks a new owner."""
    others = tuple(value for value in active if value != owner)
    assert admission_error(others, owner, max_calls=0) is None


@given(st.integers(min_value=1, max_value=20), st.text())
def test_a_configured_cap_refuses_exactly_the_call_past_it(cap, owner):
    others = tuple(f"other-{index}" for index in range(cap))
    assert admission_error(others[: cap - 1], owner + "!", max_calls=cap) is None
    assert admission_error(others, owner + "!", max_calls=cap) == "CALL_LIMIT_REACHED"


def test_admission_allows_a_new_owner_when_capacity_is_free():
    assert admission_error((), "owner") is None
    assert admission_error(("other",), "owner") is None


def test_admission_rejects_an_owner_who_already_has_a_call():
    assert admission_error(("owner",), "owner") == "CALL_LIMIT_REACHED"
    assert admission_error(("owner", "other"), "owner") == "CALL_LIMIT_REACHED"
