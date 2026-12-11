"""The bot's job carries a separate profile's CLAUDE_CONFIG_DIR (V121, live on WSL).

The bot mails each Delta message to its agent's box. On the mail drop the copy to
the seat's live session is routed by the sessions found in
$CLAUDE_CONFIG_DIR/sessions; a bot installed from a separate profile without it
read ~/.claude/sessions and reached no session. The default profile adds nothing.
"""

from __future__ import annotations

import pytest

from sessionphone import service


@pytest.fixture(autouse=True)
def _home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(service, "ears_src", lambda: None)


def test_a_separate_profile_is_carried(tmp_path):
    profile = str(tmp_path / ".claude-sessionkit")
    env = service.job("claude", python="/py", given={"CLAUDE_CONFIG_DIR": profile})["EnvironmentVariables"]
    assert env["CLAUDE_CONFIG_DIR"] == profile


@pytest.mark.parametrize("value", ["", "~/.claude", "{home}/.claude", "relative/x"])
def test_the_default_or_no_profile_adds_nothing(tmp_path, value):
    given = {"CLAUDE_CONFIG_DIR": value.format(home=tmp_path)} if value else {}
    env = service.job("claude", python="/py", given=given)["EnvironmentVariables"]
    assert "CLAUDE_CONFIG_DIR" not in env


def test_the_carry_over_guard_knows_it_is_carried():
    assert service._carried("CLAUDE_CONFIG_DIR")
