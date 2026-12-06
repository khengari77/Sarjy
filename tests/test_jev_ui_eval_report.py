"""build_report must not let a dead key or an empty run look like a clean result."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from jev_ui_eval import build_report, percentile  # noqa: E402


def record(expected, got, ms=10):
    return {"text": "t", "expected": expected, "got": got, "ms": ms}


def test_all_errors_are_counted_as_errors_not_as_a_clean_run():
    report = build_report([record("theme:light", "ERR"), record("NONE", "ERR")])
    assert (report["errors"], report["missed"], report["false_triggers"]) == (2, 0, 0)
    assert report["correct"] == 0


def test_false_triggers_missed_and_multi_are_counted_separately():
    report = build_report(
        [
            record("NONE", "theme:dark"),
            record("NONE", "MULTI"),
            record("theme:light", "NONE"),
            record("MULTI", "NONE"),
            record("MULTI", "MULTI"),
            record("NONE", "NONE"),
        ]
    )
    assert report["false_triggers"] == 2
    assert report["missed"] == 1
    assert report["multi_wrong"] == 1
    assert report["correct"] == 2


def test_percentiles_handle_empty_single_and_even_samples():
    assert percentile([], 0.5) == 0
    assert percentile([7], 0.95) == 7
    assert percentile([1, 2, 3], 1.5) == 3
    assert build_report([record("NONE", "NONE", 100), record("NONE", "NONE", 200)])["p50_ms"] == 150
    assert build_report([])["p50_ms"] == 0


def test_a_dead_key_does_not_count_multi_cases_as_wrong():
    report = build_report([record("MULTI", "ERR"), record("theme:dark", "theme:light"), record("theme:dark", "MULTI")])
    assert report["multi_wrong"] == 0
    assert report["errors"] == 1
    assert report["wrong_action"] == 2


def test_fixture_rows_are_validated_before_any_paid_call():
    from jev_ui_eval import _valid_case

    assert _valid_case({"text": "Dark mode", "expected": "theme:dark"})
    assert _valid_case({"text": "x", "expected": "MULTI"})
    assert not _valid_case("Change to light mode.")
    assert not _valid_case({"text": "x", "expected": "theme:ligth"})
    assert not _valid_case({"text": "x"})


def test_new_families_have_labels_that_round_trip_through_the_fixture_check():
    from app.domain.contracts import EndCall, MuteMicrophone, NewConversation, SetMemoryMode
    from app.domain.ui_routing import UiActionDecision, UiConfirmDecision, UiMemoryUndoDecision
    from jev_ui_eval import _valid_case, label

    decisions = {
        "confirm:EndCall": UiConfirmDecision(action=EndCall()),
        "confirm:NewConversation": UiConfirmDecision(action=NewConversation()),
        "confirm:MuteMicrophone": UiConfirmDecision(action=MuteMicrophone()),
        "memory_mode:off": UiActionDecision(action=SetMemoryMode(mode="off", scope="chat")),
        "memory_mode:default": UiActionDecision(action=SetMemoryMode(mode=None, scope="chat")),
        "memory:undo": UiMemoryUndoDecision(),
    }
    for expected, decision in decisions.items():
        assert label(decision) == expected
        assert _valid_case({"text": "x", "expected": expected})
    assert not _valid_case({"text": "x", "expected": "EndCall"})  # a call control is only ever asked about first


def test_tone_labels_round_trip_and_tone_cases_run_only_with_tones():
    from app.domain.contracts import SetTone
    from app.domain.ui_routing import UiActionDecision, UiToneRefusedDecision
    from jev_ui_eval import _valid_case, label, load_cases

    decisions = {
        "tone:serious": UiActionDecision(action=SetTone(tone="serious")),
        "tone:default": UiActionDecision(action=SetTone(tone=None)),
        "tone:refused": UiToneRefusedDecision(),
    }
    for expected, decision in decisions.items():
        assert label(decision) == expected
        assert _valid_case({"text": "x", "expected": expected})
    assert not _valid_case({"text": "x", "expected": "tone:grumpy"})
    assert not any(case["expected"].startswith("tone:") for case in load_cases(None))
    assert any(case["expected"].startswith("tone:") for case in load_cases(None, tones=True))


def test_round_labels_and_cases_run_only_with_rounds():
    from app.domain.ui_routing import UiWordleOpenDecision
    from jev_ui_eval import _valid_case, label, load_cases

    assert label(UiWordleOpenDecision(daily=True)) == "wordle:daily"
    assert label(UiWordleOpenDecision()) == "wordle:open"
    assert _valid_case({"text": "x", "expected": "wordle:daily"})
    assert not any(case["expected"] == "wordle:daily" for case in load_cases(None))
    assert any(case["expected"] == "wordle:daily" for case in load_cases(None, rounds=True))
