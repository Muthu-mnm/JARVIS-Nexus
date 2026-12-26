"""plugins/practice_mode.py — Voice/UI trigger for English Speaking Practice Mode."""
from __future__ import annotations

from core import practice

PLUGIN = {
    "name": "practice_mode",
    "description": (
        "Opens or exits JARVIS's full-screen English Speaking & Fluency Practice Studio. "
        "Use action='start' (with optional drill: conversation | roleplay | repeat | idioms, "
        "and level: beginner | intermediate | advanced) when the user asks to start English "
        "speaking practice, roleplay, pronunciation drills, or idioms practice. Use action='stop' "
        "when they ask to exit practice mode."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "start | stop | stats (default: start)",
            },
            "drill": {
                "type": "STRING",
                "description": "conversation | roleplay | repeat | idioms",
            },
            "level": {
                "type": "STRING",
                "description": "beginner | intermediate | advanced",
            },
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        params = parameters or {}
        action = str(params.get("action") or "start").strip().lower()
        drill = str(params.get("drill") or "").strip().lower()
        level = str(params.get("level") or "").strip().lower()

        if action == "stats":
            data = practice.load_practice_data()
            return (
                f"Practice stats: {data.get('streak_days', 0)}-day streak, "
                f"{data.get('total_turns', 0)} speaking turns, "
                f"{data.get('total_sessions', 0)} sessions, "
                f"{len(data.get('saved_phrases') or [])} saved phrases."
            )

        if action in ("stop", "exit", "close"):
            if player is not None and hasattr(player, "close_practice"):
                player.close_practice()
            return "Exited English Practice Studio and returned to the main dashboard."

        if player is not None and hasattr(player, "open_practice"):
            player.open_practice(drill=drill, level=level)
        chosen_drill = drill if drill in dict(practice.DRILLS) else "conversation"
        chosen_level = level if level in dict(practice.LEVELS) else "intermediate"
        return (
            f"English Practice Studio is now open in {chosen_level} {chosen_drill} mode. "
            "Greet the user briefly and invite them to start speaking."
        )
    except Exception as e:
        return f"Could not update practice mode: {e}"
