import json
import re
import sqlite3
from datetime import datetime
from threading import Lock
from pathlib import Path
import sys


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR             = get_base_dir()
_DEFAULT_MEMORY_PATH = BASE_DIR / "memory" / "long_term.json"
MEMORY_PATH          = _DEFAULT_MEMORY_PATH
DB_PATH              = BASE_DIR / "memory" / "long_term.db"
_lock                = Lock()
MAX_VALUE_LENGTH     = 380

# ── Why there are two very different numbers here ────────────────────────────
#
# There used to be one: MEMORY_MAX_CHARS = 2200, applied to the whole store. It
# was a *storage* limit, and it existed only because the entire memory was
# pasted into the system prompt on every connect — so growing the memory grew
# every single request. When it filled, _trim_to_limit() deleted the oldest
# entries and printed one line to a console nobody reads. A memory described as
# "deeply remembers projects, preferences and personal context" was in practice
# two pages long, and quietly forgot your sister's name after a few weeks.
#
# Storage and prompt budget are now separate concerns:
#
#   MEMORY_MAX_CHARS  — a runaway guard, not a feature limit. Nothing normal
#                       reaches it; a bug writing in a loop does.
#   PROMPT_CORE_CHARS — what actually rides in the system prompt every session.
#                       Smaller than the old whole-memory dump, so sessions
#                       start *faster* than before, not slower.
#
# Everything above the core stays in SQLite + FTS5 on disk and is fetched on
# demand by recall_memory — see search_memory() and format_memory_for_prompt().
MEMORY_MAX_CHARS  = 200_000
PROMPT_CORE_CHARS = 900
PROMPT_INDEX_CHARS = 420
# Most entries any one category may contribute to the core block, so a person
# with forty stored preferences still gets their sister into the prompt.
PROMPT_MAX_PER_CATEGORY = 6

_FACT_CATEGORIES = (
    "identity",
    "preferences",
    "projects",
    "relationships",
    "wishes",
    "notes",
)


def _empty_memory() -> dict:
    return {cat: {} for cat in _FACT_CATEGORIES}


def _get_db_path() -> Path:
    """Keep tests that patch MEMORY_PATH isolated from the live user database."""
    if MEMORY_PATH != _DEFAULT_MEMORY_PATH:
        return MEMORY_PATH.with_suffix(".db")
    return DB_PATH


def _pretty(key: str) -> str:
    return key.replace("_", " ").strip()


def _entry_value(entry) -> str:
    """Accept both the {'value': ..., 'updated': ...} shape and a bare string,
    because early versions of the store wrote plain strings."""
    if isinstance(entry, dict):
        return str(entry.get("value", "") or "").strip()
    return str(entry or "").strip()


def _init_schema(conn: sqlite3.Connection) -> bool:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS facts (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            category      TEXT NOT NULL,
            key           TEXT NOT NULL,
            value         TEXT NOT NULL,
            updated       TEXT NOT NULL,
            access_count  INTEGER NOT NULL DEFAULT 0,
            last_accessed TEXT NOT NULL DEFAULT '',
            UNIQUE(category, key)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS extra_blobs (
            name    TEXT PRIMARY KEY,
            payload TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS meta (
            k TEXT PRIMARY KEY,
            v TEXT NOT NULL
        )
        """
    )
    fts_ok = False
    try:
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts
            USING fts5(
                fact_id UNINDEXED,
                category,
                key_pretty,
                value,
                tokenize='porter unicode61'
            )
            """
        )
        fts_ok = True
    except sqlite3.OperationalError:
        fts_ok = False
    return fts_ok


def _open_db() -> tuple[sqlite3.Connection, bool]:
    db_path = _get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    fts_ok = _init_schema(conn)
    return conn, fts_ok


def _sync_fts_row(conn: sqlite3.Connection, fts_ok: bool, fact_id: int, category: str, key: str, value: str) -> None:
    if not fts_ok:
        return
    conn.execute("DELETE FROM facts_fts WHERE fact_id = ?", (fact_id,))
    conn.execute(
        "INSERT INTO facts_fts(fact_id, category, key_pretty, value) VALUES (?, ?, ?, ?)",
        (fact_id, category, _pretty(key), value),
    )


def _write_memory_into_db(conn: sqlite3.Connection, fts_ok: bool, data: dict) -> None:
    today = datetime.now().strftime("%Y-%m-%d")
    prev_stats = {
        (r["category"], r["key"]): (int(r["access_count"] or 0), str(r["last_accessed"] or ""))
        for r in conn.execute("SELECT category, key, access_count, last_accessed FROM facts").fetchall()
    }
    conn.execute("DELETE FROM facts")
    if fts_ok:
        conn.execute("DELETE FROM facts_fts")
    conn.execute("DELETE FROM extra_blobs")

    for cat in _FACT_CATEGORIES:
        items = data.get(cat, {})
        if not isinstance(items, dict):
            continue
        for key, entry in items.items():
            val = _entry_value(entry)
            if not val:
                continue
            updated = (entry.get("updated", "") if isinstance(entry, dict) else "") or today
            acc_count, last_acc = prev_stats.get((cat, str(key)), (0, ""))
            cur = conn.execute(
                "INSERT INTO facts(category, key, value, updated, access_count, last_accessed) VALUES (?, ?, ?, ?, ?, ?)",
                (cat, str(key), val, str(updated), acc_count, last_acc),
            )
            if cur.lastrowid is not None:
                _sync_fts_row(conn, fts_ok, int(cur.lastrowid), cat, str(key), val)

    for extra_key, extra_val in data.items():
        if extra_key in _FACT_CATEGORIES:
            continue
        conn.execute(
            "INSERT OR REPLACE INTO extra_blobs(name, payload) VALUES (?, ?)",
            (str(extra_key), json.dumps(extra_val, ensure_ascii=False)),
        )


def _read_memory_from_db(conn: sqlite3.Connection) -> dict:
    out = _empty_memory()
    for row in conn.execute("SELECT category, key, value, updated FROM facts ORDER BY id"):
        cat = row["category"]
        if cat not in out or not isinstance(out[cat], dict):
            out[cat] = {}
        out[cat][row["key"]] = {
            "value":   row["value"],
            "updated": row["updated"],
        }
    for row in conn.execute("SELECT name, payload FROM extra_blobs"):
        try:
            out[row["name"]] = json.loads(row["payload"])
        except Exception:
            pass
    return out


def _sync_from_json_if_needed(conn: sqlite3.Connection, fts_ok: bool) -> None:
    if not MEMORY_PATH.exists():
        return
    try:
        mtime_ns = str(MEMORY_PATH.stat().st_mtime_ns)
    except Exception:
        return
    meta_row = conn.execute("SELECT v FROM meta WHERE k = 'json_mtime_ns'").fetchone()
    fact_count = conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
    blob_count = conn.execute("SELECT COUNT(*) FROM extra_blobs").fetchone()[0]
    already_empty = (fact_count == 0 and blob_count == 0)
    if not already_empty and meta_row is not None and meta_row["v"] == mtime_ns:
        return
    try:
        raw = json.loads(MEMORY_PATH.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return
    except Exception as e:
        print(f"[Memory] ⚠️ Load error: {e}")
        return
    _write_memory_into_db(conn, fts_ok, raw)
    conn.execute("INSERT OR REPLACE INTO meta(k, v) VALUES ('json_mtime_ns', ?)", (mtime_ns,))
    conn.commit()


def _write_json_mirror_locked(conn: sqlite3.Connection, memory: dict) -> None:
    MEMORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    MEMORY_PATH.write_text(
        json.dumps(memory, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    try:
        mtime_ns = str(MEMORY_PATH.stat().st_mtime_ns)
        conn.execute("INSERT OR REPLACE INTO meta(k, v) VALUES ('json_mtime_ns', ?)", (mtime_ns,))
    except Exception:
        pass


def load_memory() -> dict:
    with _lock:
        try:
            conn, fts_ok = _open_db()
            try:
                _sync_from_json_if_needed(conn, fts_ok)
                return _read_memory_from_db(conn)
            finally:
                conn.close()
        except Exception as e:
            print(f"[Memory] ⚠️ SQLite load error: {e}")
            if not MEMORY_PATH.exists():
                return _empty_memory()
            try:
                data = json.loads(MEMORY_PATH.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    base = _empty_memory()
                    for key in base:
                        if key not in data:
                            data[key] = {}
                    return data
            except Exception:
                pass
            return _empty_memory()


def _all_entries(memory: dict) -> list[tuple]:
    entries = []
    for cat, items in memory.items():
        if not isinstance(items, dict):
            continue
        for key, entry in items.items():
            if isinstance(entry, dict) and "value" in entry:
                entries.append((cat, key, entry))
    return entries


# Set by main.py so a trim can reach the activity log. Deleting something a
# person told you and mentioning it only on stdout is how a memory loses trust.
_trim_notifier = None


def set_trim_notifier(fn) -> None:
    """Register a callable(str) that surfaces trims to the user."""
    global _trim_notifier
    _trim_notifier = fn


def _trim_to_limit(memory: dict) -> dict:
    if len(json.dumps(memory, ensure_ascii=False)) <= MEMORY_MAX_CHARS:
        return memory
    entries = _all_entries(memory)
    entries.sort(key=lambda t: t[2].get("updated", "0000-00-00"))
    dropped = []
    for cat, key, _ in entries:
        if len(json.dumps(memory, ensure_ascii=False)) <= MEMORY_MAX_CHARS:
            break
        del memory[cat][key]
        dropped.append(f"{cat}/{key}")
        print(f"[Memory] 🗑️  Trimmed {cat}/{key}")
    if dropped and _trim_notifier:
        try:
            _trim_notifier(
                f"SYS: Memory full — forgot {len(dropped)} oldest entries "
                f"({', '.join(dropped[:3])}{'…' if len(dropped) > 3 else ''})"
            )
        except Exception:
            pass
    return memory


def save_memory(memory: dict) -> None:
    if not isinstance(memory, dict):
        return
    memory = _trim_to_limit(memory)
    with _lock:
        conn, fts_ok = _open_db()
        try:
            _write_memory_into_db(conn, fts_ok, memory)
            _write_json_mirror_locked(conn, memory)
            conn.commit()
        finally:
            conn.close()


def _truncate_value(val: str) -> str:
    if isinstance(val, str) and len(val) > MAX_VALUE_LENGTH:
        return val[:MAX_VALUE_LENGTH].rstrip() + "…"
    return val


def _recursive_update(target: dict, updates: dict) -> bool:
    changed = False
    for key, value in updates.items():
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if isinstance(value, dict) and "value" not in value:
            if key not in target or not isinstance(target[key], dict):
                target[key] = {}
                changed = True
            if _recursive_update(target[key], value):
                changed = True
        else:
            new_val  = _truncate_value(str(value["value"] if isinstance(value, dict) else value))
            entry    = {"value": new_val, "updated": datetime.now().strftime("%Y-%m-%d")}
            existing = target.get(key, {})
            if not isinstance(existing, dict) or existing.get("value") != new_val:
                target[key] = entry
                changed = True
    return changed


def update_memory(memory_update: dict) -> dict:
    if not isinstance(memory_update, dict) or not memory_update:
        return load_memory()
    memory = load_memory()
    if _recursive_update(memory, memory_update):
        save_memory(memory)
        print(f"[Memory] 💾 Saved: {list(memory_update.keys())}")
    return memory


# Identity is always in the prompt; these categories compete for the remaining
# budget by recency.
_CATEGORY_LABELS = {
    "preferences":   "Preferences",
    "projects":      "Active projects / goals",
    "relationships": "People in their life",
    "wishes":        "Wishes / plans",
    "notes":         "Notes",
}

_IDENTITY_FIELDS = ["name", "age", "birthday", "city", "job",
                    "language", "school", "nationality"]


def format_memory_for_prompt(memory: dict | None) -> str:
    """Build the memory block that goes into the system prompt.

    This used to dump everything. It now sends three things:

      1. IDENTITY  - always, in full. It is small, and it is wrong for the
         assistant to have to look up your name.
      2. RECENT    - the most recently updated entries from every other
         category, up to PROMPT_CORE_CHARS.
      3. AN INDEX  - the *keys* of everything else, values omitted, backed by
         SQLite + FTS5 recall_memory lookup.
    """
    user_mem_path = MEMORY_PATH.parent / "USER_MEMORY.md"
    user_mem_text = ""
    if user_mem_path.exists():
        try:
            user_mem_text = user_mem_path.read_text(encoding="utf-8").strip()
        except Exception:
            user_mem_text = ""

    if not memory:
        return user_mem_text

    core_lines: list[str] = []
    if user_mem_text:
        core_lines.append(user_mem_text)

    # 1. Identity - always, in full
    identity_start = len(core_lines)
    identity = memory.get("identity", {}) or {}
    for field in _IDENTITY_FIELDS:
        val = _entry_value(identity.get(field))
        if not val:
            continue
        if field == "language":
            core_lines.append(
                f"Has spoken to you in: {val} (an observation about the past — "
                f"always answer in the language of their CURRENT message)")
        else:
            core_lines.append(f"{field.title()}: {val}")
    for key, entry in identity.items():
        if key in _IDENTITY_FIELDS:
            continue
        val = _entry_value(entry)
        if val:
            core_lines.append(f"{_pretty(key).title()}: {val}")

    # 2. Everything else, most recently updated first
    rest: list[tuple[str, str, str, str]] = []   # (updated, cat, key, value)
    for cat in _CATEGORY_LABELS:
        for key, entry in (memory.get(cat, {}) or {}).items():
            val = _entry_value(entry)
            if not val:
                continue
            updated = (entry.get("updated", "") if isinstance(entry, dict) else "") or "0000-00-00"
            rest.append((updated, cat, key, val))
    rest.sort(key=lambda t: t[0], reverse=True)

    used    = sum(len(l) + 1 for l in core_lines[identity_start:])
    shown: dict[str, list[str]] = {}
    overflow: dict[str, list[str]] = {}

    per_cat_used: dict[str, int] = {}
    for _updated, cat, key, val in rest:
        line = f"  - {_pretty(key).title()}: {val}"
        if (per_cat_used.get(cat, 0) < PROMPT_MAX_PER_CATEGORY
                and used + len(line) + 1 <= PROMPT_CORE_CHARS):
            shown.setdefault(cat, []).append(line)
            per_cat_used[cat] = per_cat_used.get(cat, 0) + 1
            used += len(line) + 1
        else:
            overflow.setdefault(cat, []).append(_pretty(key))

    indexed: list[str] = []
    if overflow:
        cats  = [c for c in _CATEGORY_LABELS if overflow.get(c)]
        cursor = {c: 0 for c in cats}
        while cats:
            for cat in list(cats):
                i = cursor[cat]
                if i >= len(overflow[cat]):
                    cats.remove(cat)
                    continue
                indexed.append(overflow[cat][i])
                cursor[cat] = i + 1

    for cat, label in _CATEGORY_LABELS.items():
        if shown.get(cat):
            core_lines.append("")
            core_lines.append(f"{label}:")
            core_lines.extend(shown[cat])

    if not core_lines and not indexed:
        return ""

    out = [
        "[WHAT YOU KNOW ABOUT THIS PERSON — use naturally, never recite like a list]",
        *core_lines,
    ]

    # 3. The index of what is on disk but not in this prompt
    if indexed:
        budget, names = PROMPT_INDEX_CHARS, []
        for n in indexed:
            if budget - len(n) - 2 < 0:
                break
            names.append(n)
            budget -= len(n) + 2
        if names:
            out.append("")
            out.append(
                "[ALSO REMEMBERED — values not shown here. Call recall_memory "
                "with a keyword to read any of these before saying you do not know]"
            )
            out.append(", ".join(names)
                       + (f" (+{len(indexed) - len(names)} more)"
                          if len(indexed) > len(names) else ""))

    return "\n".join(out) + "\n"


# ── Hybrid SQLite + FTS5 Recall ──────────────────────────────────────────────

def _score(query_words: list[str], cat: str, key: str, value: str) -> int:
    """Fast lexical relevance score (supplementing FTS5 BM25 on exact substrings/paths)."""
    hay_key = _pretty(key).lower()
    hay_val = value.lower()
    score   = 0
    for w in query_words:
        if not w:
            continue
        if w == hay_key:
            score += 10
        elif w in hay_key:
            score += 6
        if w in hay_val:
            score += 3
        if w in cat:
            score += 1
    return score


def _fts_query(words: list[str]) -> str:
    """Build a safe FTS5 prefix-OR query that tolerates punctuation and FTS keywords."""
    terms = []
    for w in words:
        clean = re.sub(r"[^0-9A-Za-z_]", "", w)
        if len(clean) >= 2:
            terms.append(f'"{clean}"*')
    return " OR ".join(terms)


def _search_memory_with_total(query: str, limit: int = 8, *, track_access: bool = True) -> tuple[list[dict], int]:
    """Structured hybrid recall combining SQLite FTS5 BM25, substring matching, and frequency."""
    raw_query = (query or "").strip()
    words = [w for w in re.split(r"[^\w]+", raw_query.lower()) if len(w) > 1]

    with _lock:
        conn, fts_ok = _open_db()
        try:
            _sync_from_json_if_needed(conn, fts_ok)
            all_rows = conn.execute(
                "SELECT id, category, key, value, updated, access_count FROM facts"
            ).fetchall()
            if not all_rows:
                return [], 0

            if not words:
                out = [
                    {
                        "id":       r["id"],
                        "category": r["category"],
                        "key":      r["key"],
                        "value":    r["value"],
                        "updated":  r["updated"],
                        "score":    1.0,
                    }
                    for r in all_rows
                ]
                out.sort(key=lambda r: (r["updated"] or "0000-00-00", r["key"]), reverse=True)
                return out[:max(1, limit)], len(out)

            bm25_scores: dict[int, float] = {}
            fts_q = _fts_query(words)
            if fts_ok and fts_q:
                try:
                    fts_hits = conn.execute(
                        """
                        SELECT fact_id, -bm25(facts_fts, 0.5, 3.0, 1.5) AS rank
                        FROM facts_fts
                        WHERE facts_fts MATCH ?
                        ORDER BY rank DESC
                        LIMIT ?
                        """,
                        (fts_q, max(20, limit * 4)),
                    ).fetchall()
                    for hr in fts_hits:
                        bm25_scores[int(hr["fact_id"])] = max(0.5, float(hr["rank"]) * 10.0)
                except sqlite3.OperationalError:
                    pass

            scored: list[dict] = []
            for r in all_rows:
                fid = int(r["id"])
                lex = float(_score(words, r["category"], r["key"], r["value"]))
                fts = bm25_scores.get(fid, 0.0)
                if lex <= 0.0 and fts <= 0.0:
                    continue
                freq_boost = min(20, int(r["access_count"] or 0)) * 0.2
                total = fts + lex + freq_boost
                scored.append(
                    {
                        "id":       fid,
                        "category": r["category"],
                        "key":      r["key"],
                        "value":    r["value"],
                        "updated":  r["updated"],
                        "score":    round(total, 3),
                    }
                )

            scored.sort(key=lambda r: (-r["score"], r["key"]))
            top = scored[:max(1, limit)]
            if track_access and top:
                now_str = datetime.now().strftime("%Y-%m-%d")
                for item in top:
                    conn.execute(
                        "UPDATE facts SET access_count = access_count + 1, last_accessed = ? WHERE id = ?",
                        (now_str, item["id"]),
                    )
                conn.commit()
            return top, len(scored)
        finally:
            conn.close()


def search_memory_entries(query: str, limit: int = 8) -> list[dict]:
    """Structured hybrid recall combining SQLite FTS5 BM25, substring matching, and frequency."""
    top, _total = _search_memory_with_total(query, limit=limit, track_access=True)
    return top


def search_memory(query: str, limit: int = 8) -> str:
    """Find stored facts matching `query`. Backs the recall_memory tool.

    An empty query returns recent stored facts, capped — used when the user
    asks "what do you remember about me?".
    """
    raw_query = (query or "").strip()
    top, total_matching = _search_memory_with_total(raw_query, limit=limit, track_access=True)
    if not top:
        return (f"Nothing stored about '{query}'." if query
                else "I have not stored anything about this person yet.")

    lines = [f"{r['category']}/{_pretty(r['key'])}: {r['value']}" for r in top]
    head = (f"Stored facts matching '{query}':" if query
            else "Everything currently stored:")
    more = (f"\n(+{total_matching - len(lines)} more — search with a narrower keyword)"
            if total_matching > len(lines) else "")
    return head + "\n" + "\n".join(lines) + more


def recall_context(query: str, limit: int = 4) -> list[dict]:
    """Return compact structured memory hits for planner/context injection."""
    top, _ = _search_memory_with_total(query, limit=limit, track_access=False)
    return [
        {
            "category": r["category"],
            "key":      r["key"],
            "value":    r["value"],
            "updated":  r["updated"],
        }
        for r in top
    ]


def all_entries_for_ui() -> list[dict]:
    """Flat list for the memory panel: what JARVIS knows, and when it learned it.
    Sorted newest first so the panel opens on what changed most recently."""
    memory = load_memory()
    rows = []
    for cat, items in memory.items():
        if not isinstance(items, dict):
            continue
        for key, entry in items.items():
            val = _entry_value(entry)
            if not val:
                continue
            rows.append({
                "category": cat,
                "key":      key,
                "value":    val,
                "updated":  (entry.get("updated", "") if isinstance(entry, dict) else ""),
            })
    rows.sort(key=lambda r: (r["updated"] or "0000-00-00"), reverse=True)
    return rows


def remember(key: str, value: str, category: str = "notes") -> str:
    valid = set(_FACT_CATEGORIES)
    if category not in valid:
        category = "notes"
    update_memory({category: {key: {"value": value}}})
    return f"Remembered: {category}/{key} = {value}"


def forget(key: str, category: str = "notes") -> str:
    memory = load_memory()
    cat    = memory.get(category, {})
    if key in cat:
        del cat[key]
        memory[category] = cat
        save_memory(memory)
        return f"Forgotten: {category}/{key}"
    return f"Not found: {category}/{key}"


forget_memory = forget


# ── Session memory ─────────────────────────────────────────────────────────────

_SESSION_MAX = 3   # safety cap — in practice 0-1 entries after pop


def save_session_summary(summary: str, language: str = "") -> None:
    """Append a 1-2 sentence session summary to memory['sessions']."""
    summary = (summary or "").strip()
    if not summary:
        return
    memory   = load_memory()
    sessions = memory.get("sessions", [])
    if not isinstance(sessions, list):
        sessions = []
    entry: dict = {
        "date":    datetime.now().strftime("%Y-%m-%d"),
        "summary": summary[:280],
    }
    if language:
        entry["language"] = language
    sessions.append(entry)
    memory["sessions"] = sessions[-_SESSION_MAX:]
    save_memory(memory)
    print(f"[Memory] 📝 Session saved ({entry['date']}): {summary[:60]}…")


def pop_last_session() -> dict | None:
    """
    Return AND remove the most recent session entry.
    Calling this consumes the entry so it is never repeated in future briefings.
    """
    memory = load_memory()
    sessions = memory.get("sessions", [])
    if not isinstance(sessions, list) or not sessions:
        return None
    entry = sessions.pop()
    memory["sessions"] = sessions
    save_memory(memory)
    return entry
