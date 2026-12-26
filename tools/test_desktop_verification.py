"""Regression tests for self-verifying desktop, file, and browser controls.

Run with:
    python -m unittest tools.test_desktop_verification -v
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from actions import browser_control as bc
from actions import computer_control as cc
from actions import file_controller as fc
from actions import screen_agent as sa
from core.screenview import Element, ROLE_LISTITEM, ROLE_TAB, View


class DesktopVerificationTests(unittest.TestCase):
    def test_verify_write_focus_blocks_own_window(self):
        with patch("core.screenview._foreground", return_value=("pythonw.exe", "JARVIS", 999, 0)), \
             patch("core.screenview.is_own_pid", return_value=True):
            ok, msg = cc._verify_write_focus("chrome.exe", "Two Sum - LeetCode")
        self.assertFalse(ok)
        self.assertIn("JARVIS", msg)

    def test_verify_write_focus_blocks_browser_url_bar(self):
        url_bar = Element(
            eid=1, role="edit", name="Address and search bar", value="",
            left=120, top=48, width=700, height=34, focused=True,
        )
        view = View(
            app="chrome.exe", title="Two Sum - LeetCode", pid=4242,
            window_rect=(0, 0, 1280, 800), elements=[url_bar], digest="v1",
        )
        with patch("core.screenview._foreground", return_value=("chrome.exe", "Two Sum - LeetCode", 4242, 0)), \
             patch("core.screenview.is_own_pid", return_value=False), \
             patch("core.screenview.look", return_value=view):
            ok_code, msg = cc._verify_write_focus("chrome.exe", "Two Sum - LeetCode", wants_url_bar=False)
            ok_url, _ = cc._verify_write_focus("chrome.exe", "Two Sum - LeetCode", wants_url_bar=True)
        self.assertFalse(ok_code)
        self.assertIn("address/search bar", msg)
        self.assertTrue(ok_url)

    def test_vision_click_reports_unverified_when_screen_unchanged(self):
        before = View(app="explorer.exe", title="Downloads", pid=111, digest="same")
        after_same = View(app="explorer.exe", title="Downloads", pid=111, digest="same")
        after_diff = View(app="explorer.exe", title="Downloads", pid=111, digest="changed")

        with patch("actions.computer_control._screen_find", return_value=(400, 300)), \
             patch("actions.computer_control._click", return_value="Clicked (400, 300) [left]"), \
             patch("core.screenview.window_pid_at", return_value=111), \
             patch("core.screenview.is_own_pid", return_value=False), \
             patch("core.screenview._foreground", return_value=("explorer.exe", "Downloads", 111, 0)), \
             patch("core.screenview.changed", side_effect=lambda a, b: a.digest != b.digest), \
             patch("core.screenview.look", side_effect=[before, after_same]):
            res_same = cc._vision_click("Run button")
        self.assertTrue(res_same.startswith("status=unverified"), res_same)

        with patch("actions.computer_control._screen_find", return_value=(400, 300)), \
             patch("actions.computer_control._click", return_value="Clicked (400, 300) [left]"), \
             patch("core.screenview.window_pid_at", return_value=111), \
             patch("core.screenview.is_own_pid", return_value=False), \
             patch("core.screenview._foreground", return_value=("explorer.exe", "Downloads", 111, 0)), \
             patch("core.screenview.changed", side_effect=lambda a, b: a.digest != b.digest), \
             patch("core.screenview.look", side_effect=[before, after_diff]):
            res_diff = cc._vision_click("Run button")
        self.assertTrue(res_diff.startswith("status=done"), res_diff)

    def test_editor_write_unverified_when_save_title_missing(self):
        v_empty = View(app="Code.exe", title="Visual Studio Code", pid=700, elements=[], digest="c1")
        with patch("actions.computer_control._require_pyautogui"), \
             patch("core.screenview.front_windows", side_effect=[
                 [(700, "Code.exe", "Visual Studio Code")],
                 [(700, "Code.exe", "Untitled-1 - Visual Studio Code")],
             ]), \
             patch("actions.computer_control._select_write_target", return_value=(700, "Code.exe", "Visual Studio Code")), \
             patch("core.screenview.look", return_value=v_empty), \
             patch("actions.computer_control._verify_write_focus", return_value=(True, "Visual Studio Code")), \
             patch("actions.computer_control._paste_preserve_clipboard", return_value=True), \
             patch("actions.computer_control.pyautogui"):
            res = cc._editor_write("print(1)", filename="demo.py", save=True)
        self.assertTrue(res.startswith("status=unverified"), res)

    def test_screen_agent_tab_priority_and_file_open(self):
        tab = Element(eid=1, role=ROLE_TAB, name="final resume Ashwin Kumar", value="", left=20, top=10, width=180, height=28)
        row = Element(eid=2, role=ROLE_LISTITEM, name="final resume Ashwin Kumar.pdf", value="", left=240, top=320, width=920, height=28)
        hits = sa._find_matches([tab, row], "final resume Ashwin Kumar", allow_tabs=True, app_name="explorer.exe")
        self.assertEqual([h.eid for h in hits], [2])
        self.assertEqual(sa._find_matches([tab], "final resume Ashwin Kumar", allow_tabs=False, app_name="explorer.exe"), [])

        with tempfile.TemporaryDirectory(dir=str(Path.home())) as td:
            sample = Path(td) / "final resume Ashwin Kumar.pdf"
            sample.write_text("dummy", encoding="utf-8")
            opened = []
            with patch("actions.file_controller._get_downloads", return_value=Path(td)), \
                 patch("actions.file_controller.os.startfile", side_effect=lambda p: opened.append(p)):
                res = fc.file_controller({"action": "open", "name": "final resume Ashwin Kumar"})
            self.assertTrue(res.startswith("status=done"), res)
            self.assertEqual(opened, [str(sample)])

    def test_browser_switch_tab_unverified_when_title_unchanged(self):
        tab1 = Element(eid=1, role=ROLE_TAB, name="Google", value="", left=10, top=10, width=140, height=30, selected=True)
        tab2 = Element(eid=2, role=ROLE_TAB, name="YouTube", value="", left=160, top=10, width=140, height=30, selected=False)
        v_same = View(app="chrome.exe", title="Google - Chrome", pid=505, elements=[tab1, tab2], digest="b1")
        with patch("actions.browser_control._find_browser_windows", return_value=[(505, "chrome.exe", "Google - Chrome")]), \
             patch("core.screenact.focus_window", return_value=type("A", (), {"ok": True})()), \
             patch("core.screenview.look", return_value=v_same), \
             patch("core.screenview.front_windows", return_value=[(505, "chrome.exe", "Google - Chrome")]), \
             patch("pyautogui.moveTo"), \
             patch("pyautogui.click"):
            res = bc._switch_native_tab("chrome", target="YouTube")
        self.assertTrue(res.startswith("status=unverified"), res)


if __name__ == "__main__":
    unittest.main()
