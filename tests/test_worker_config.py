import os

import pytest
from config import first_event_seconds, provider_credentials, read_worker_environment, require_values


def test_first_event_seconds_defaults_and_validates():
    assert first_event_seconds({}) == 2.5
    assert first_event_seconds({"GENERATION_FIRST_EVENT_SECONDS": "1.25"}) == 1.25
    for bad in ("0.4", "31", "not-a-number"):
        with pytest.raises(ValueError, match="GENERATION_FIRST_EVENT_SECONDS"):
            first_event_seconds({"GENERATION_FIRST_EVENT_SECONDS": bad})


def test_cli_imported_job_gets_file_credentials_without_mutating_environment(tmp_path):
    file = tmp_path / ".env"
    file.write_text(
        "AGENT_SERVICE_SECRET=local-secret\nAPI_INTERNAL_URL=http://localhost:8000\nDEEPSEEK_API_KEY=local-key\n"
    )
    before = dict(os.environ)
    result = read_worker_environment(file, {})
    assert require_values(result, "AGENT_SERVICE_SECRET", "DEEPSEEK_API_KEY") == {
        "AGENT_SERVICE_SECRET": "local-secret",
        "DEEPSEEK_API_KEY": "local-key",
    }
    assert dict(os.environ) == before


def test_injected_environment_takes_precedence_and_missing_values_fail_closed(tmp_path):
    file = tmp_path / ".env"
    file.write_text("AGENT_SERVICE_SECRET=file-secret\n")
    assert (
        read_worker_environment(file, {"AGENT_SERVICE_SECRET": "injected-secret"})["AGENT_SERVICE_SECRET"]
        == "injected-secret"
    )
    with pytest.raises(ValueError, match="AGENT_SERVICE_SECRET"):
        require_values(read_worker_environment(file, {"AGENT_SERVICE_SECRET": ""}), "AGENT_SERVICE_SECRET")


def test_credentials_are_speech_and_deepseek_only():
    # There is no fallback model, so an OpenAI key in the environment is never handed to the provider factory.
    values = {"DEEPGRAM_API_KEY": "deepgram", "DEEPSEEK_API_KEY": "deepseek", "OPENAI_API_KEY": "openai"}
    assert provider_credentials(values) == {"DEEPGRAM_API_KEY": "deepgram", "DEEPSEEK_API_KEY": "deepseek"}
