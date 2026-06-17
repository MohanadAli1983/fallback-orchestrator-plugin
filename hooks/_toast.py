"""Cross-platform best-effort desktop notification for the fallback-orchestrator
hooks. Windows -> WinRT toast via PowerShell; macOS -> osascript; Linux ->
notify-send. Every failure is swallowed: a notification problem must never break
a hook."""
from __future__ import annotations

import base64
import platform
import shutil
import subprocess


def _xml_escape(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&apos;"))


def _windows(title: str, body: str) -> None:
    xml = ("<toast><visual><binding template=\"ToastGeneric\">"
           f"<text>{_xml_escape(title)}</text><text>{_xml_escape(body)}</text>"
           "</binding></visual></toast>")
    ps = (
        "[void][Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime];"
        "[void][Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom.XmlDocument,ContentType=WindowsRuntime];"
        "$x=New-Object Windows.Data.Xml.Dom.XmlDocument;"
        f"$x.LoadXml('{xml}');"
        "$t=New-Object Windows.UI.Notifications.ToastNotification $x;"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
        "'Claude Code - Fallback Orchestrator').Show($t)"
    )
    enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
    exe = shutil.which("powershell") or shutil.which("pwsh")
    if exe:
        subprocess.run([exe, "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
                       capture_output=True, timeout=10)


def _macos(title: str, body: str) -> None:
    t = title.replace('"', "'")
    b = body.replace('"', "'")
    subprocess.run(["osascript", "-e", f'display notification "{b}" with title "{t}"'],
                   capture_output=True, timeout=10)


def _linux(title: str, body: str) -> None:
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", title, body], capture_output=True, timeout=10)


def show_toast(title: str, body: str) -> None:
    """Best-effort desktop notification. Never raises.
    Set FALLBACK_NO_TOAST=1 to disable (used by tests / headless environments)."""
    import os
    if os.environ.get("FALLBACK_NO_TOAST"):
        return
    try:
        system = platform.system()
        if system == "Windows":
            _windows(title, body)
        elif system == "Darwin":
            _macos(title, body)
        else:
            _linux(title, body)
    except Exception:
        pass  # notifications are best-effort; hooks must never break on them
