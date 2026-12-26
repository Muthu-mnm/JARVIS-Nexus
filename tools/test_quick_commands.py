"""Run with python -m unittest tools.test_quick_commands."""
import unittest
from dataclasses import replace
from unittest.mock import patch

from actions.screen_agent import screen_agent
from core import screenact, screenview
from core.quick_commands import route


class Commands(unittest.TestCase):
    def test_single_step(self):
        self.assertEqual(route("Please open Google Chrome!")[0], "open_app")
        self.assertEqual(route("Close Eco Lite")[1]["action"], "close_app")
        self.assertEqual(route("open YouTube in Chrome")[1],
                         dict(action="go_to", browser="chrome", url="https://www.youtube.com/"))

    def test_conversation(self):
        for text in ("Open Chrome and search for cats", "don't close Chrome",
                     "close everything", "what is Chrome?", "open file:///secret"):
            self.assertIsNone(route(text))

    def setUp(self):
        self.button = screenview.Element(1, "button", "Next", "", 1, 1, 100, 40)
        self.view = screenview.View(app="test", pid=789, degraded=False,
                                    elements=[self.button], os_name="windows")
        for owner, attr, value in [(screenview, "look", self.view),
                                   (screenview, "foreground_pid", 789),
                                   (screenact, "click", screenact.Act(True, "click"))]:
            p = patch.object(owner, attr, return_value=value)
            self.addCleanup(p.stop)
            setattr(self, attr, p.start())

    def test_new_label(self):
        after = screenview.View(app="test", pid=789, degraded=False,
                                elements=[screenview.Element(2, "button", "Finish", "", 1, 1, 100, 40)])
        self.look.side_effect = [self.view, after]
        result = screen_agent(dict(action="click", label="Next", expect="Finish"))
        self.assertTrue(result.startswith("status=done"), result)
        self.click.assert_called_once()

    def test_ambiguous(self):
        self.view.elements.append(self.button)
        self.assertIn("Multiple controls", screen_agent(dict(action="click", label="Next")))
        self.click.assert_not_called()

    def test_focus_change(self):
        self.foreground_pid.return_value = 790
        self.assertIn("foreground changed", screen_agent(dict(action="click", label="Next")))
        self.click.assert_not_called()

    def test_confirmation(self):
        self.view.elements[0] = replace(self.button, name="Delete")
        with patch("core.confirm.request", return_value="pending") as gate:
            self.assertEqual(screen_agent(dict(action="click", label="Delete")), "pending")
            gate.assert_called_once()
        self.click.assert_not_called()
