"""Unit tests for SQLite + FTS5 hybrid long-term memory in memory/memory_manager.py.

Run with:
    python -m unittest tools.test_memory_sqlite -v
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from memory import memory_manager as mm


class MemorySQLiteTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_json = Path(self._tmp.name) / "long_term.json"
        self.tmp_db = self.tmp_json.with_suffix(".db")
        p = patch.object(mm, "MEMORY_PATH", self.tmp_json)
        self.addCleanup(p.stop)
        p.start()

    def test_migrates_legacy_json_and_supports_fts_stemming(self):
        legacy = {
            "identity": {"name": {"value": "Alex", "updated": "2026-01-01"}},
            "preferences": {"preferred_ide": {"value": "Visual Studio Code with Python venv", "updated": "2026-01-02"}},
            "projects": {"jarvis_app": {"value": "Building multimodal desktop assistant", "updated": "2026-01-03"}},
            "relationships": {},
            "wishes": {},
            "notes": {},
            "monitors": {"abc": {"topic": "AI agents"}},
            "sessions": [{"date": "2026-01-03", "summary": "Tested SQLite FTS5"}],
        }
        self.tmp_json.write_text(json.dumps(legacy), encoding="utf-8")

        loaded = mm.load_memory()
        self.assertEqual(loaded["identity"]["name"]["value"], "Alex")
        self.assertEqual(loaded["monitors"]["abc"]["topic"], "AI agents")
        self.assertTrue(self.tmp_db.exists())

        # Stemmed + prefix FTS5 search ("builds" -> "Building", "studio" -> "Visual Studio Code")
        res = mm.search_memory("studio")
        self.assertIn("Visual Studio Code", res)

        res_stem = mm.search_memory("builds")
        self.assertIn("Building multimodal desktop assistant", res_stem)

        ctx = mm.recall_context("visual")
        self.assertTrue(ctx and ctx[0]["key"] == "preferred_ide")

    def test_remember_forget_session_and_access_persistence(self):
        mm.remember("editor_setup", "VS Code + pytest in workspace", category="projects")
        mm.search_memory("editor")
        mm.remember("theme_color", "Cyan HUD", category="preferences")

        con = sqlite3.connect(str(self.tmp_db))
        row = con.execute(
            "SELECT access_count FROM facts WHERE category='projects' AND key='editor_setup'"
        ).fetchone()
        con.close()
        self.assertEqual(row[0], 1)

        out = mm.forget("theme_color", category="preferences")
        self.assertIn("Forgotten", out)
        self.assertIn("Nothing stored", mm.search_memory("Cyan"))

        mm.save_session_summary("Completed Step 2 memory upgrade", language="English")
        popped = mm.pop_last_session()
        self.assertIsNotNone(popped)
        self.assertEqual(popped["summary"], "Completed Step 2 memory upgrade")
        self.assertIsNone(mm.pop_last_session())

    def test_external_json_update_syncs_into_sqlite(self):
        mm.remember("city", "Chennai", category="identity")
        time.sleep(0.02)
        raw = json.loads(self.tmp_json.read_text(encoding="utf-8"))
        raw["monitors"] = {"m1": {"topic": "Python releases"}}
        self.tmp_json.write_text(json.dumps(raw), encoding="utf-8")

        loaded = mm.load_memory()
        self.assertEqual(loaded["monitors"]["m1"]["topic"], "Python releases")

    def test_prompt_formatting_and_ui_entries(self):
        mm.update_memory({
            "identity": {"name": "Sam", "language": "English"},
            "projects": {"nexus": "Desktop AI assistant"},
        })
        prompt_block = mm.format_memory_for_prompt(mm.load_memory())
        self.assertIn("Name: Sam", prompt_block)
        self.assertIn("Desktop AI assistant", prompt_block)
        entries = mm.all_entries_for_ui()
        self.assertTrue(any(e["key"] == "nexus" for e in entries))


if __name__ == "__main__":
    unittest.main()
