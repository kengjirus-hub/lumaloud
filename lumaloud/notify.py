"""การแจ้งเตือนของ OS (best-effort — ส่งไม่ได้ก็ไม่กระทบการวิเคราะห์)

macOS   : osascript "display notification" (ส่งข้อความเป็น argv — ไม่ประกอบเป็นโค้ด AppleScript)
Windows : PowerShell + Windows.UI.Notifications (ข้อความส่งผ่าน environment variable — ไม่ประกอบเป็นคำสั่ง)
Linux   : notify-send (ถ้ามี)
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys

log = logging.getLogger(__name__)

_PS_TOAST = r"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$x = $t.GetElementsByTagName('text')
$x.Item(0).AppendChild($t.CreateTextNode($env:QC_NOTIFY_TITLE)) > $null
$x.Item(1).AppendChild($t.CreateTextNode($env:QC_NOTIFY_BODY)) > $null
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($t))
"""


def notify(title: str, body: str) -> None:
    title, body = str(title)[:120], str(body)[:400]
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["osascript", "-e", "on run argv", "-e",
                              "display notification (item 2 of argv) with title (item 1 of argv)", "-e", "end run",
                              title, body], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif os.name == "nt":
            env = {**os.environ, "QC_NOTIFY_TITLE": title, "QC_NOTIFY_BODY": body}
            subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command",
                              _PS_TOAST], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        elif shutil.which("notify-send"):
            subprocess.Popen(["notify-send", "--app-name=Lumaloud", title, body],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        log.debug("notify failed: %s", e)
