"""core/practice.py — English Speaking & Fluency Practice Mode backend.

Handles persistent progress (`memory/practice.json`), zero-token curated drill
banks, and lightweight distributed AI coaching (`distributed=True` in
`core.gemini`) to minimise token consumption and distribute load across
configured API keys and healthy model pools.
"""
from __future__ import annotations

import datetime
import json
import random
import sys
import threading
from pathlib import Path

if getattr(sys, "frozen", False):
    _BASE = Path(sys.executable).parent
else:
    _BASE = Path(__file__).resolve().parent.parent

PRACTICE_FILE = _BASE / "memory" / "practice.json"
_LOCK = threading.Lock()

DRILLS = (
    ("conversation", "Conversation"),
    ("roleplay", "Roleplay"),
    ("repeat", "Repeat"),
    ("idioms", "Idioms"),
)
LEVELS = (
    ("beginner", "Beginner"),
    ("intermediate", "Intermediate"),
    ("advanced", "Advanced"),
)
COACH_MODES = (
    ("gentle", "Gentle"),
    ("strict", "Strict"),
    ("end", "Review at End"),
)

_BUILTIN_PROMPTS: dict[tuple[str, str], list[dict[str, str]]] = {
    ("conversation", "beginner"): [
        {
            "prompt": "Tell me about your typical morning routine from waking up to starting your day.",
            "hint": "Use simple present tense and time words: first, then, after that, usually.",
            "phrase": "start my day",
            "meaning": "begin your morning activities",
        },
        {
            "prompt": "What is your favorite food or meal, and why do you enjoy it?",
            "hint": "Describe taste, ingredients, or when you usually eat it.",
            "phrase": "comfort food",
            "meaning": "food that makes you feel relaxed and happy",
        },
    ],
    ("conversation", "intermediate"): [
        {
            "prompt": "Describe a skill you recently learned or want to improve this year. What makes it challenging?",
            "hint": "Try comparing how you started vs. where you are now.",
            "phrase": "get the hang of",
            "meaning": "learn how to do something smoothly",
        },
        {
            "prompt": "If you could spend a week working from anywhere in the world, where would you go and why?",
            "hint": "Use 'I would...' and give 2 clear reasons.",
            "phrase": "change of pace",
            "meaning": "something different from your usual routine",
        },
    ],
    ("conversation", "advanced"): [
        {
            "prompt": "How has AI changed the way people learn and solve problems in your field—for better or worse?",
            "hint": "Structure with a clear stance, one concrete example, and a balanced counterpoint.",
            "phrase": "double-edged sword",
            "meaning": "something that has both helpful and harmful effects",
        },
        {
            "prompt": "Walk me through a decision you made under pressure and what you would refine in hindsight.",
            "hint": "Use concise cause-and-effect transitions like 'consequently' or 'in retrospect'.",
            "phrase": "in hindsight",
            "meaning": "looking back and understanding something after it happened",
        },
    ],
    ("roleplay", "beginner"): [
        {
            "prompt": "Cafe Roleplay: You are ordering a coffee and a snack, and asking if they have Wi-Fi.",
            "hint": "Try polite requests: 'Could I have...', 'Do you happen to have...'",
            "phrase": "for here or to go",
            "meaning": "eating at the cafe vs. taking it with you",
        },
        {
            "prompt": "Airport Roleplay: Ask the gate agent about a delayed flight and where to wait.",
            "hint": "Keep it polite and clear: 'Excuse me, could you tell me...'",
            "phrase": "boarding pass",
            "meaning": "the ticket/pass needed to get on a plane",
        },
    ],
    ("roleplay", "intermediate"): [
        {
            "prompt": "Job Interview: Tell me about a tricky problem you solved and how you handled it.",
            "hint": "Use STAR structure: Situation -> Task -> Action -> Result.",
            "phrase": "take ownership",
            "meaning": "take responsibility for solving an issue",
        },
        {
            "prompt": "Team Standup: Explain what you finished yesterday, what you are tackling today, and one blocker.",
            "hint": "Keep each part to 1 crisp sentence.",
            "phrase": "iron out",
            "meaning": "resolve small remaining problems",
        },
    ],
    ("roleplay", "advanced"): [
        {
            "prompt": "Stakeholder Pushback: Politely negotiate a realistic deadline when a client asks to double the scope.",
            "hint": "Acknowledge the goal first, then trade scope vs. timeline clearly.",
            "phrase": "meet halfway",
            "meaning": "reach a fair compromise",
        },
        {
            "prompt": "Executive Pitch: Pitch a new workflow improvement in 45 seconds focusing on measurable impact.",
            "hint": "Lead with the outcome before technical details.",
            "phrase": "bottom line",
            "meaning": "the most important final result",
        },
    ],
    ("repeat", "beginner"): [
        {
            "prompt": "Read aloud clearly: \"Could you please speak a little more slowly? I want to make sure I understand.\"",
            "hint": "Pause briefly after 'slowly?' and stress 'make sure'.",
            "phrase": "make sure",
            "meaning": "confirm something carefully",
        },
        {
            "prompt": "Read aloud clearly: \"I'm looking forward to catching up with you later this week.\"",
            "hint": "Link 'looking forward to' smoothly without rushing.",
            "phrase": "catch up",
            "meaning": "talk and share recent updates",
        },
    ],
    ("repeat", "intermediate"): [
        {
            "prompt": "Read aloud clearly: \"Even though the schedule was tight, we managed to wrap everything up on time.\"",
            "hint": "Keep steady rhythm across 'managed to wrap everything up'.",
            "phrase": "wrap up",
            "meaning": "finish or complete something",
        },
        {
            "prompt": "Read aloud clearly: \"Let's touch base tomorrow morning once we've reviewed the latest numbers.\"",
            "hint": "Articulate 'we've reviewed' clearly.",
            "phrase": "touch base",
            "meaning": "briefly connect or check in",
        },
    ],
    ("repeat", "advanced"): [
        {
            "prompt": "Read aloud clearly: \"To hit the ground running, we'll align on priorities before diving into implementation.\"",
            "hint": "Emphasise 'align on priorities' and pause cleanly before 'before'.",
            "phrase": "hit the ground running",
            "meaning": "start something quickly with full energy",
        },
        {
            "prompt": "Read aloud clearly: \"While the initial prototype looked promising, scaling it reliably required rethinking the architecture.\"",
            "hint": "Drop pitch slightly on 'rethinking the architecture' to sound decisive.",
            "phrase": "from the ground up",
            "meaning": "completely from the beginning",
        },
    ],
    ("idioms", "beginner"): [
        {
            "prompt": "Use the phrase \"piece of cake\" (very easy) in a sentence about something you know well.",
            "hint": "Example: 'Making scrambled eggs is a piece of cake for me.'",
            "phrase": "piece of cake",
            "meaning": "something very easy to do",
        },
        {
            "prompt": "Use the phrase \"break the ice\" (start friendly conversation) in your own short story or sentence.",
            "hint": "Think of meeting new classmates or coworkers.",
            "phrase": "break the ice",
            "meaning": "make people feel comfortable at first",
        },
    ],
    ("idioms", "intermediate"): [
        {
            "prompt": "Use \"on the same page\" (agreeing / sharing understanding) in a sentence about teamwork.",
            "hint": "Try: 'Before we start, let's make sure everyone is on the same page.'",
            "phrase": "on the same page",
            "meaning": "having the same understanding or agreement",
        },
        {
            "prompt": "Use \"figure out\" (solve or understand) in a sentence about a problem you recently solved.",
            "hint": "Past tense: 'I finally figured out why...'",
            "phrase": "figure out",
            "meaning": "understand or find the answer to something",
        },
    ],
    ("idioms", "advanced"): [
        {
            "prompt": "Use \"cut corners\" (skip quality to save time/money) naturally while discussing project quality.",
            "hint": "Example: 'Cutting corners early usually creates twice as much work later.'",
            "phrase": "cut corners",
            "meaning": "do something cheaply or quickly at the cost of quality",
        },
        {
            "prompt": "Use \"read between the lines\" (understand hidden meaning) in a realistic workplace or social example.",
            "hint": "Connect what someone said vs. what they actually meant.",
            "phrase": "read between the lines",
            "meaning": "notice the implied meaning that isn't stated directly",
        },
    ],
}


def _default_data() -> dict:
    return {
        "streak_days": 0,
        "last_practice_date": "",
        "total_sessions": 0,
        "total_turns": 0,
        "saved_phrases": [],
        "saved_mistakes": [],
        "sessions": [],
    }


def load_practice_data() -> dict:
    with _LOCK:
        if not PRACTICE_FILE.exists():
            return _default_data()
        try:
            raw = json.loads(PRACTICE_FILE.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return _default_data()
            out = _default_data()
            out.update(raw)
            return out
        except Exception:
            return _default_data()


def _save_practice_data(data: dict) -> None:
    with _LOCK:
        PRACTICE_FILE.parent.mkdir(parents=True, exist_ok=True)
        PRACTICE_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def record_turn() -> dict:
    """Increment total speaking turns and update the daily streak."""
    today = datetime.date.today().isoformat()
    yesterday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    data = load_practice_data()
    data["total_turns"] = int(data.get("total_turns") or 0) + 1
    last = str(data.get("last_practice_date") or "")
    if last != today:
        if last == yesterday:
            data["streak_days"] = int(data.get("streak_days") or 0) + 1
        else:
            data["streak_days"] = max(1, int(data.get("streak_days") or 0) if not last else 1)
        data["last_practice_date"] = today
    _save_practice_data(data)
    return data


def save_phrase(phrase: str, meaning: str = "", example: str = "") -> dict:
    p = str(phrase or "").strip()
    data = load_practice_data()
    if not p:
        return data
    items = [x for x in (data.get("saved_phrases") or []) if str(x.get("phrase", "")).lower() != p.lower()]
    items.insert(0, {
        "phrase": p,
        "meaning": str(meaning or "").strip(),
        "example": str(example or "").strip(),
        "saved_at": datetime.date.today().isoformat(),
    })
    data["saved_phrases"] = items[:60]
    _save_practice_data(data)
    return data


def save_mistake(you_said: str, better: str, tip: str = "") -> dict:
    ys = str(you_said or "").strip()
    bt = str(better or "").strip()
    data = load_practice_data()
    if not ys or not bt:
        return data
    items = [x for x in (data.get("saved_mistakes") or []) if str(x.get("you_said", "")).lower() != ys.lower()]
    items.insert(0, {
        "you_said": ys,
        "better": bt,
        "tip": str(tip or "").strip(),
        "saved_at": datetime.date.today().isoformat(),
    })
    data["saved_mistakes"] = items[:60]
    _save_practice_data(data)
    return data


def record_session(drill: str, level: str, turns_count: int, summary: str) -> dict:
    data = load_practice_data()
    data["total_sessions"] = int(data.get("total_sessions") or 0) + 1
    sessions = list(data.get("sessions") or [])
    sessions.insert(0, {
        "date": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "drill": drill,
        "level": level,
        "turns": int(turns_count),
        "summary": str(summary or "")[:400],
    })
    data["sessions"] = sessions[:30]
    _save_practice_data(data)
    return data


def builtin_prompt(drill: str, level: str, exclude: str = "") -> dict[str, str]:
    pool = _BUILTIN_PROMPTS.get((drill, level)) or _BUILTIN_PROMPTS[("conversation", "intermediate")]
    choices = [p for p in pool if p["prompt"] != exclude] or pool
    return dict(random.choice(choices))


def generate_prompt(drill: str, level: str, exclude: str = "", use_ai: bool = True) -> dict[str, str]:
    """Fetch a fresh compact prompt via distributed REST APIs, falling back to local bank."""
    if not use_ai:
        return builtin_prompt(drill, level, exclude=exclude)
    try:
        from core import gemini
        ask = (
            f"English speaking coach. Give 1 fresh {level} '{drill}' prompt"
            + (f" (different from: {exclude[:80]})" if exclude else "")
            + ". Reply JSON only: "
            '{"prompt":"1-2 sentences","hint":"short speaking tip","phrase":"useful idiom/phrase","meaning":"short meaning"}'
        )
        res = gemini.as_json(ask, tier=gemini.FAST, timeout_ms=8000, distributed=True)
        if isinstance(res, dict) and str(res.get("prompt") or "").strip():
            return {
                "prompt": str(res["prompt"]).strip(),
                "hint": str(res.get("hint") or "").strip(),
                "phrase": str(res.get("phrase") or "").strip(),
                "meaning": str(res.get("meaning") or "").strip(),
            }
    except Exception as e:
        print(f"[Practice] prompt generation fallback: {e}")
    return builtin_prompt(drill, level, exclude=exclude)


def analyze_turn(user_text: str, drill: str, level: str, coach_mode: str) -> dict | None:
    """Analyse one spoken/typed user turn using distributed FAST REST models.

    Returns None when coach_mode=='end' (saving tokens) or when input is too short.
    """
    txt = str(user_text or "").strip()
    if coach_mode == "end" or len(txt.split()) < 3:
        return None
    try:
        from core import gemini
        strict_note = (
            "Flag any grammar, tense, article, or preposition mistake."
            if coach_mode == "strict"
            else "Only flag clear grammar errors or awkward phrasing; ignore minor pauses."
        )
        ask = (
            f"English {level} {drill} coach. {strict_note}\n"
            f"User said: {txt[:350]}\n"
            'Reply JSON only: {"needs_polish":bool,"better":"natural sentence if needs_polish else empty",'
            '"tip":"1 short tip","vocab":[{"phrase":"optional useful phrase","meaning":"short meaning"}]}'
        )
        res = gemini.as_json(ask, tier=gemini.FAST, timeout_ms=9000, distributed=True)
        if isinstance(res, dict):
            vocab = []
            for v in (res.get("vocab") or [])[:2]:
                if isinstance(v, dict) and v.get("phrase"):
                    vocab.append({
                        "phrase": str(v["phrase"]).strip(),
                        "meaning": str(v.get("meaning") or "").strip(),
                    })
            return {
                "needs_polish": bool(res.get("needs_polish")) and bool(str(res.get("better") or "").strip()),
                "you_said": txt,
                "better": str(res.get("better") or "").strip(),
                "tip": str(res.get("tip") or "").strip(),
                "vocab": vocab,
            }
    except Exception as e:
        print(f"[Practice] turn analysis skipped: {e}")
    return None


def generate_review(turns: list[tuple[str, str]], mistakes: list[dict], drill: str, level: str) -> dict:
    """Produce an End-of-Session Summary via one compact distributed SMART call."""
    compact_turns = "\n".join(f"{who}: {msg[:180]}" for who, msg in turns[-10:])
    compact_errs = "; ".join(f"{m.get('you_said', '')} -> {m.get('better', '')}" for m in mistakes[:6])
    try:
        from core import gemini
        if turns:
            ask = (
                f"English speaking session review ({level}, {drill}).\n"
                f"Exchanges:\n{compact_turns}\n"
                f"Corrections noted: {compact_errs or 'none'}\n"
                'Reply JSON only: {"summary":"2 concise sentences on fluency & progress",'
                '"strengths":["short point"],"focus":["short point"]}'
            )
            res = gemini.as_json(ask, tier=gemini.SMART, timeout_ms=10000, distributed=True)
            if isinstance(res, dict) and str(res.get("summary") or "").strip():
                return {
                    "summary": str(res["summary"]).strip(),
                    "strengths": [str(s) for s in (res.get("strengths") or [])[:3]],
                    "focus": [str(f) for f in (res.get("focus") or [])[:3]],
                }
    except Exception as e:
        print(f"[Practice] review fallback: {e}")

    user_turns = sum(1 for who, _ in turns if who == "YOU")
    return {
        "summary": (
            f"Completed {user_turns} speaking turns in {level.title()} {drill.title()} mode"
            + (f" with {len(mistakes)} phrasing refinements saved." if mistakes else " cleanly.")
        ),
        "strengths": ["Active speaking engagement"],
        "focus": [m.get("tip") or m.get("better", "") for m in mistakes[:2] if m.get("better")] or ["Keep building daily fluency"],
    }
