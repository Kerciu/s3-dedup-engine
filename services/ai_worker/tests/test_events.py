"""Tests for the optional AI events JSONL writer."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from const.grpc import AI_EVENTS_PATH_ENV
from events import append_event, events_path


def test_append_event_disabled_without_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv(AI_EVENTS_PATH_ENV, raising=False)
    monkeypatch.chdir(tmp_path)
    assert events_path() is None
    append_event({"image_key": "a.jpg"})
    assert list(tmp_path.iterdir()) == []


def test_blank_env_counts_as_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(AI_EVENTS_PATH_ENV, "   ")
    assert events_path() is None


def test_append_event_writes_one_json_line_per_call(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "nested" / "ai-events.jsonl"
    monkeypatch.setenv(AI_EVENTS_PATH_ENV, str(path))
    append_event({"image_key": "a.jpg", "distance": 0.5})
    append_event({"image_key": "b.jpg", "distance": 1.0})
    lines = path.read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["image_key"] for line in lines] == ["a.jpg", "b.jpg"]


def test_append_event_survives_unwritable_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv(AI_EVENTS_PATH_ENV, str(tmp_path))  # a directory
    with caplog.at_level(logging.WARNING):
        append_event({"image_key": "a.jpg"})
    assert "could not append ai event" in caplog.text
