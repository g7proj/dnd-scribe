"""Unit tests for cross-platform OS notification helpers."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from src.core.exceptions import DnDScribeError
from src.core.os_utils import open_external_url, send_desktop_notification


def test_send_desktop_notification_empty_returns_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Empty title and message should skip spawning any OS command."""
    mock_popen = MagicMock()
    monkeypatch.setattr("src.core.os_utils.subprocess.Popen", mock_popen)

    assert send_desktop_notification("   ", "\n") is False
    mock_popen.assert_not_called()


def test_send_desktop_notification_windows_uses_env_vars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Windows notifications should pass untrusted text via env vars, not script args."""
    mock_popen = MagicMock()
    monkeypatch.setattr("src.core.os_utils.sys.platform", "win32")
    monkeypatch.setattr("src.core.os_utils.subprocess.Popen", mock_popen)

    title = "DnD Scribe $(whoami)"
    msg = "Done\nLine 2"
    assert send_desktop_notification(title, msg) is True

    mock_popen.assert_called_once()
    args, kwargs = mock_popen.call_args
    cmd = args[0]
    assert cmd[0] == "powershell"
    assert title not in " ".join(cmd)
    assert kwargs["env"]["DND_SCRIBE_TITLE"] == "DnD Scribe $(whoami)"
    assert kwargs["env"]["DND_SCRIBE_MSG"] == "Done Line 2"


def test_send_desktop_notification_macos_uses_argv(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """macOS notifications should pass title and message as osascript argv items."""
    mock_popen = MagicMock()
    monkeypatch.setattr("src.core.os_utils.sys.platform", "darwin")
    monkeypatch.setattr("src.core.os_utils.subprocess.Popen", mock_popen)

    assert send_desktop_notification("Title", "Body") is True

    mock_popen.assert_called_once()
    cmd = mock_popen.call_args.args[0]
    assert cmd[0] == "osascript"
    assert cmd[-3:] == ["--", "Title", "Body"]


def test_send_desktop_notification_linux_with_and_without_binary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Linux notifications should use notify-send when available and no-op otherwise."""
    mock_popen = MagicMock()
    monkeypatch.setattr("src.core.os_utils.sys.platform", "linux")
    monkeypatch.setattr("src.core.os_utils.subprocess.Popen", mock_popen)

    monkeypatch.setattr("src.core.os_utils.shutil.which", lambda _: None)
    assert send_desktop_notification("Title", "Body") is False
    mock_popen.assert_not_called()

    monkeypatch.setattr("src.core.os_utils.shutil.which", lambda _: "/usr/bin/notify-send")
    assert send_desktop_notification("Title", "Body") is True
    assert mock_popen.call_args.args[0] == ["/usr/bin/notify-send", "--", "Title", "Body"]


def test_send_desktop_notification_swallows_os_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OS errors while launching notifications must return False without raising."""
    monkeypatch.setattr("src.core.os_utils.sys.platform", "darwin")
    monkeypatch.setattr(
        "src.core.os_utils.subprocess.Popen",
        MagicMock(side_effect=OSError("boom")),
    )

    assert send_desktop_notification("Title", "Body") is False


def test_open_external_url_valid_and_invalid_schemes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """open_external_url should allow http/https URLs and reject unsafe schemes."""
    calls: list[tuple[str, int]] = []
    monkeypatch.setattr(
        "src.core.os_utils.webbrowser.open",
        lambda url, new=0: calls.append((url, new)) or True,
    )

    open_external_url(" https://aistudio.google.com/apikey ")
    assert calls == [("https://aistudio.google.com/apikey", 2)]

    with pytest.raises(DnDScribeError):
        open_external_url("javascript:alert(1)")

    with pytest.raises(DnDScribeError):
        open_external_url("file:///etc/passwd")

    with pytest.raises(DnDScribeError):
        open_external_url("https://")

    monkeypatch.setattr(
        "src.core.os_utils.webbrowser.open",
        lambda _url, new=0: False,
    )
    with pytest.raises(DnDScribeError):
        open_external_url("https://example.com")
