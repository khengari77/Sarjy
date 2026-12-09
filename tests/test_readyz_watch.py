"""scripts/readyz_watch.sh: Telegram messages go out only when the live site's state changes.

A fake curl on PATH answers the site check from a list of (code, body) replies and records Telegram sends.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "readyz_watch.sh"
URL = "https://sarjy.test/readyz"

FAKE_CURL = r"""#!/usr/bin/env bash
out=""; url=""; texts=()
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out=$2; shift 2 ;;
    -w|--max-time) shift 2 ;;
    --data-urlencode) texts+=("$2"); shift 2 ;;
    -*) shift ;;
    *) url=$1; shift ;;
  esac
done
if [[ "$url" == */sendMessage ]]; then
  printf '%s\n' "$url" "${texts[@]}" >>"$FAKE_DIR/sends"
  printf '%s' "${FAKE_TELEGRAM_CODE:-200}"
  exit 0
fi
n=$(cat "$FAKE_DIR/count" 2>/dev/null || echo 0); echo $((n + 1)) >"$FAKE_DIR/count"
reply=$(sed -n "$((n + 1))p" "$FAKE_DIR/replies"); [ -n "$reply" ] || reply=$(tail -n 1 "$FAKE_DIR/replies")
code=${reply%% *}; body=${reply#* }
[ "$code" = 000 ] && exit 28
printf '%s' "$body" >"$out"
printf '%s' "$code"
"""


def run_watch(tmp_path, replies, *, previous=None, telegram_code="200", test_alert=False):
    fake = tmp_path / "bin"
    fake.mkdir(exist_ok=True)
    (fake / "curl").write_text(FAKE_CURL)
    (fake / "curl").chmod(0o755)
    (tmp_path / "replies").write_text("".join(f"{code} {json.dumps(body)}\n" for code, body in replies))
    state = tmp_path / "state"
    if previous is not None:
        state.write_text(previous + "\n")
    env = {
        **os.environ,
        "PATH": f"{fake}:{os.environ['PATH']}",
        "FAKE_DIR": str(tmp_path),
        "FAKE_TELEGRAM_CODE": telegram_code,
        "WATCH_URL": URL,
        "STATE_FILE": str(state),
        "TELEGRAM_BOT_TOKEN": "bot-token-test",
        "TELEGRAM_CHAT_ID": "4242",
        "TELEGRAM_API": "https://telegram.test",
        "RETRY_SECONDS": "0",
        "TEST_ALERT": "true" if test_alert else "false",
    }
    result = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=30)
    sends_file = tmp_path / "sends"
    sends = sends_file.read_text().splitlines() if sends_file.exists() else []
    texts = [line.removeprefix("text=") for line in sends if line.startswith("text=")]
    return result, (state.read_text().strip() if state.exists() else None), texts, sends


OK = (200, {"status": "ok"})
DISK_FULL = (503, {"status": "database_disk_full"})


def test_up_and_still_up_sends_nothing(tmp_path):
    result, state, texts, _ = run_watch(tmp_path, [OK], previous="up")
    assert result.returncode == 0
    assert (state, texts) == ("up", [])


def test_first_run_with_no_state_and_site_up_sends_nothing(tmp_path):
    result, state, texts, _ = run_watch(tmp_path, [OK])
    assert result.returncode == 0
    assert (state, texts) == ("up", [])


def test_going_down_with_a_full_disk_says_so(tmp_path):
    result, state, texts, sends = run_watch(tmp_path, [DISK_FULL], previous="up")
    assert result.returncode == 0
    assert state == "down"
    assert texts == [f"Sarjy is DOWN: the database disk is full. {URL}"]
    assert sends[0] == "https://telegram.test/botbot-token-test/sendMessage"
    assert "chat_id=4242" in sends
    assert "bot-token-test" not in result.stdout + result.stderr


@pytest.mark.parametrize(
    ("reply", "detail"),
    [
        ((503, {"status": "database_unavailable"}), "the database is down or not answering"),
        ((503, {"status": "api_unavailable"}), "the API is not answering"),
        ((502, "Bad Gateway"), "HTTP 502"),
        (("000", ""), "the site did not answer"),
    ],
)
def test_other_failures_are_named(tmp_path, reply, detail):
    _, state, texts, _ = run_watch(tmp_path, [reply], previous="up")
    assert state == "down"
    assert texts == [f"Sarjy is DOWN: {detail}. {URL}"]


def test_no_answer_on_the_last_attempt_is_not_blamed_on_an_earlier_reply(tmp_path):
    _, state, texts, _ = run_watch(tmp_path, [DISK_FULL, DISK_FULL, ("000", "")], previous="up")
    assert state == "down"
    assert texts == [f"Sarjy is DOWN: the site did not answer. {URL}"]


def test_still_down_sends_nothing_more(tmp_path):
    result, state, texts, _ = run_watch(tmp_path, [DISK_FULL], previous="down")
    assert result.returncode == 0
    assert (state, texts) == ("down", [])


def test_coming_back_says_so(tmp_path):
    _, state, texts, _ = run_watch(tmp_path, [OK], previous="down")
    assert state == "up"
    assert texts == [f"Sarjy is back up. {URL}"]


def test_one_failed_attempt_then_ok_is_not_down(tmp_path):
    _, state, texts, _ = run_watch(tmp_path, [DISK_FULL, OK], previous="up")
    assert (state, texts) == ("up", [])
    assert (tmp_path / "count").read_text().strip() == "2"


def test_down_needs_every_attempt_to_fail(tmp_path):
    _, state, _, _ = run_watch(tmp_path, [DISK_FULL, DISK_FULL, DISK_FULL], previous="up")
    assert state == "down"
    assert (tmp_path / "count").read_text().strip() == "3"


def test_a_failed_send_fails_the_run_and_keeps_the_old_state(tmp_path):
    result, state, _, _ = run_watch(tmp_path, [DISK_FULL], previous="up", telegram_code="401")
    assert result.returncode == 1
    assert state == "up"
    assert "Telegram send failed: HTTP 401" in result.stdout


def test_a_test_alert_reports_the_current_state(tmp_path):
    _, state, texts, _ = run_watch(tmp_path, [OK], previous="up", test_alert=True)
    assert state == "up"
    assert texts == ["Sarjy watch test: alerts reach you. Right now the site is up."]


def test_missing_settings_fail_loudly(tmp_path):
    env = {key: value for key, value in os.environ.items() if key != "WATCH_URL"}
    result = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode != 0
    assert "WATCH_URL is not set" in result.stderr
