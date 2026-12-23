"""SQLite storage for the typing trainer.

This is the source of truth for word stats, and the agent never does the
arithmetic — the plain functions below own attempts / misses / streak /
graduation.

Everything here reads and writes whichever profile is active for the current
request, so the practice loop never has to know there's more than one.
"""

from __future__ import annotations

import difflib
import sqlite3
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from string import ascii_lowercase

BASE_DIR = Path(__file__).resolve().parent.parent

# Clean hits in a row before a word graduates from "drilling" to "mastered".
MASTERY_STREAK = 10
# Days a mastered word rests before it is re-tested, by how many re-tests it has
# passed since it graduated. Past the end, the last interval repeats.
REVIEW_INTERVALS_DAYS = (1, 3, 7, 21)
_REVIEW_CASES = " ".join(
    f"WHEN {i} THEN {days}" for i, days in enumerate(REVIEW_INTERVALS_DAYS[:-1])
)
# SQL for "this mastered word has rested as long as its review count earns".
# Shared by the pick of which words to re-test and by the grading of one, so the
# two can't disagree. Built from the ints above, never from anything typed.
_REVIEW_DUE = (
    "(last_seen IS NULL OR last_seen <= datetime('now', '-' || "
    f"(CASE reviews {_REVIEW_CASES} ELSE {REVIEW_INTERVALS_DAYS[-1]} END) "
    "|| ' days'))"
)


@dataclass(frozen=True)
class Profile:
    """One self-contained world: its own database, seed list, and transcripts.

    Separate *files* rather than a flag column on every row. A flag is only as
    good as the WHERE clause you remember to write, and the one thing this
    feature has to guarantee is that a throwaway session can never touch the
    real numbers.
    """

    db: Path
    sessions: Path
    seeds: tuple[Path, ...]


PROFILES: dict[str, Profile] = {
    "personal": Profile(
        db=BASE_DIR / "typing.db",
        sessions=BASE_DIR / "sessions",
        # The committed example list first, so a fresh clone isn't empty, then
        # your real list on top (not committed) if it exists. Dedup on insert
        # means it doesn't matter if a word's in both.
        seeds=(BASE_DIR / "seed_words.txt", BASE_DIR / "seed_words_personal.txt"),
    ),
    "testing": Profile(
        db=BASE_DIR / "typing_test.db",
        sessions=BASE_DIR / "sessions_test",
        seeds=(BASE_DIR / "seed_words.txt",),
    ),
}

DEFAULT_PROFILE = "personal"

_active: ContextVar[str] = ContextVar("profile", default=DEFAULT_PROFILE)


def use_profile(name: str) -> None:
    """Point every subsequent read and write at one profile."""
    if name not in PROFILES:
        raise ValueError(f"unknown profile: {name!r}")
    _active.set(name)


def active_profile() -> Profile:
    return PROFILES[_active.get()]


def _char_diff(sentence: str, typed: str) -> difflib.SequenceMatcher[str]:
    """The character diff behind character accuracy and key stats.

    Case doesn't count, the same as the red letters on the Practice board.
    """
    # autojunk off: past 200 characters it would skip common letters like spaces
    return difflib.SequenceMatcher(
        None, sentence.lower(), typed.lower(), autojunk=False
    )


def correct_chars(sentence: str, typed: str) -> int:
    """How many characters of `typed` match `sentence`."""
    return sum(
        block.size for block in _char_diff(sentence, typed).get_matching_blocks()
    )


@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    """Commit on success, roll back on error, and always close.

    sqlite3's own context manager only handles the transaction, so a bare
    `with sqlite3.connect(...)` leaves the connection open until it's garbage
    collected.
    """
    conn = sqlite3.connect(active_profile().db)
    conn.row_factory = sqlite3.Row
    # So the stats queries can grade each drill in SQL
    conn.create_function("correct_chars", 2, correct_chars, deterministic=True)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    """One connection for a run of writes that must all land or none of them.

    Pass it as `conn` to the functions below. Without it each of them opens its
    own connection and commits on its own, which is what leaves half a session
    behind when something fails partway through.
    """
    with _connect() as conn:
        yield conn


@contextmanager
def _use(conn: sqlite3.Connection | None) -> Iterator[sqlite3.Connection]:
    """The caller's connection if it passed one, otherwise a fresh one that
    commits when the block ends."""
    if conn is not None:
        yield conn
    else:
        with _connect() as own:
            yield own


def init_db() -> None:
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS words (
                id        INTEGER PRIMARY KEY,
                word      TEXT UNIQUE NOT NULL,
                attempts  INTEGER NOT NULL DEFAULT 0,
                misses    INTEGER NOT NULL DEFAULT 0,
                streak    INTEGER NOT NULL DEFAULT 0,
                status    TEXT NOT NULL DEFAULT 'drilling',
                source    TEXT NOT NULL DEFAULT 'seed',
                last_seen TEXT
            );

            CREATE TABLE IF NOT EXISTS sessions (
                id         INTEGER PRIMARY KEY,
                started_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS session_new_words (
                id         INTEGER PRIMARY KEY,
                session_id INTEGER NOT NULL REFERENCES sessions(id),
                word       TEXT NOT NULL,
                reason     TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS attempts (
                id         INTEGER PRIMARY KEY,
                word       TEXT NOT NULL,
                typed      TEXT NOT NULL,
                correct    INTEGER NOT NULL,
                session_id INTEGER REFERENCES sessions(id),
                timestamp  TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS misspellings (
                word      TEXT PRIMARY KEY,
                typed     TEXT NOT NULL,
                misses    INTEGER NOT NULL DEFAULT 1,
                last_seen TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS drills (
                id          INTEGER PRIMARY KEY,
                sentence    TEXT NOT NULL,
                typed       TEXT NOT NULL,
                duration_ms INTEGER NOT NULL,
                session_id  INTEGER REFERENCES sessions(id),
                timestamp   TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS free_type_words (
                id          INTEGER PRIMARY KEY,
                word        TEXT NOT NULL,
                typed       TEXT NOT NULL,
                correct     INTEGER NOT NULL,
                duration_ms INTEGER NOT NULL,
                timestamp   TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS punctuation_misses (
                id        INTEGER PRIMARY KEY,
                mark      TEXT NOT NULL,
                kind      TEXT NOT NULL,
                sentence  TEXT NOT NULL,
                typed     TEXT NOT NULL,
                timestamp TEXT NOT NULL DEFAULT (datetime('now'))
            );
            """
        )
        # Tables created before sessions existed keep their old shape, because
        # CREATE TABLE IF NOT EXISTS won't alter them. Rows from back then stay
        # NULL: those drills predate any notion of a session, and guessing at
        # their boundaries from timestamps would invent history we don't have.
        _add_column(conn, "attempts", "session_id INTEGER REFERENCES sessions(id)")
        _add_column(conn, "drills", "session_id INTEGER REFERENCES sessions(id)")
        _add_column(conn, "words", "reviews INTEGER NOT NULL DEFAULT 0")


# The tables _add_column may alter. The name goes into SQL as text, so nothing else gets through.
MIGRATABLE_TABLES = {"attempts", "drills", "words"}


def _add_column(conn: sqlite3.Connection, table: str, declaration: str) -> None:
    """Add a column to an existing table, no-op if it's already there."""
    if table not in MIGRATABLE_TABLES:
        raise ValueError(f"unknown table: {table}")
    name = declaration.split()[0]
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    if name not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {declaration}")


# Dated backups kept per profile; older ones are deleted.
BACKUPS_KEPT = 7


def backup_daily(keep: int = BACKUPS_KEPT) -> Path | None:
    """Copy the active profile's database into backups/ once a day.

    Runs at startup, and `--reload` restarts many times a day, so a day that
    already has a backup is skipped. Returns the new file, or None if skipped.
    """
    source = active_profile().db
    if not source.exists():
        return None
    folder = source.parent / "backups"
    dest = folder / f"{source.stem}-{datetime.now():%Y-%m-%d}.db"
    if dest.exists():
        return None
    folder.mkdir(exist_ok=True)
    # Written under a temp name first, so a copy that dies halfway never
    # passes for today's backup.
    partial = dest.with_suffix(".partial")
    with _connect() as conn:
        target = sqlite3.connect(partial)
        try:
            conn.backup(target)
        finally:
            target.close()
    partial.replace(dest)
    for old in sorted(folder.glob(f"{source.stem}-*.db"))[:-keep]:
        old.unlink()
    return dest


def start_session(conn: sqlite3.Connection | None = None) -> int:
    """Open a session and return its id, to stamp on this sitting's rows."""
    with _use(conn) as connection:
        cursor = connection.execute("INSERT INTO sessions DEFAULT VALUES")
        return int(cursor.lastrowid)


def add_word(
    word: str, source: str = "seed", conn: sqlite3.Connection | None = None
) -> bool:
    """Add a word if it isn't already tracked. Returns whether it was new.

    Duplicates are impossible rather than merely avoided: `words.word` is UNIQUE
    and the insert is OR IGNORE, so a repeat is a silent no-op instead of an
    error. Lowercasing here is what makes that hold for "Necessary" as well as
    "necessary". The return value only exists so a caller can tell the user
    which of the two just happened.
    """
    word = word.strip().lower()
    if not word:
        return False
    with _use(conn) as connection:
        cursor = connection.execute(
            "INSERT OR IGNORE INTO words (word, source) VALUES (?, ?)",
            (word, source),
        )
        if cursor.rowcount == 0 and source == "user":
            # Seeding and the agent leave an ignored word alone; asking for it
            # yourself is what brings it back.
            cursor = connection.execute(
                "UPDATE words SET status = 'drilling', streak = 0 "
                "WHERE word = ? AND status = 'ignored'",
                (word,),
            )
        return cursor.rowcount > 0


def ignore_word(word: str, conn: sqlite3.Connection | None = None) -> bool:
    """Take a word out of rotation. Returns whether it was tracked and not already out.

    The row stays, marked 'ignored', rather than being deleted: `add_word` is
    OR IGNORE on the UNIQUE word, so a surviving row is what stops the seed
    file from re-adding it on the next boot.
    """
    with _use(conn) as connection:
        cursor = connection.execute(
            "UPDATE words SET status = 'ignored' WHERE word = ? AND status != 'ignored'",
            (word.strip().lower(),),
        )
        return cursor.rowcount > 0


def record_misspelling(
    word: str, typed: str, conn: sqlite3.Connection | None = None
) -> int:
    """Count one misspelling of an untracked word. Returns the running total.

    Separate from `attempts`, which is the record of words already on your list.
    A word only lives here while it's on its way onto that list, and the count
    has to survive a session: ten sentences is nowhere near enough to get the
    same word wrong three times.
    """
    word = word.strip().lower()
    with _use(conn) as connection:
        row = connection.execute(
            """
            INSERT INTO misspellings (word, typed) VALUES (?, ?)
            ON CONFLICT(word) DO UPDATE
                SET misses = misses + 1,
                    typed = excluded.typed,
                    last_seen = datetime('now')
            RETURNING misses
            """,
            (word, typed),
        ).fetchone()
    return row["misses"]


def clear_misspelling(word: str, conn: sqlite3.Connection | None = None) -> None:
    """Forget the running count, once the word has earned its place on the list."""
    with _use(conn) as connection:
        connection.execute(
            "DELETE FROM misspellings WHERE word = ?", (word.strip().lower(),)
        )


def seed_from_file(path: Path) -> int:
    """Load one-word-per-line seed list. Returns how many lines were read."""
    if not path.exists():
        return 0
    words = [line.strip() for line in path.read_text().splitlines() if line.strip()]
    for word in words:
        add_word(word, source="seed")
    return len(words)


def count_drilling_words(conn: sqlite3.Connection | None = None) -> int:
    """How many words are still in rotation. Mastered ones don't count, so the
    list makes room for itself as you improve.

    Inside a transaction, pass its connection: another connection can't see the
    words that transaction has added but not committed yet."""
    with _use(conn) as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS n FROM words WHERE status = 'drilling'"
        ).fetchone()
    return row["n"]


def get_drilling_words(limit: int = 10) -> list[str]:
    """Words still in rotation, worst first: never-practiced, then high miss-rate."""
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT word FROM words
            WHERE status = 'drilling'
            ORDER BY (attempts = 0) DESC,
                     CAST(misses AS REAL) / MAX(attempts, 1) DESC,
                     COALESCE(last_seen, '') ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [row["word"] for row in rows]


def get_random_drilling_word() -> str | None:
    """One word off your weak list at random, for a repeat session."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT word FROM words WHERE status = 'drilling' ORDER BY RANDOM() LIMIT 1"
        ).fetchone()
    return row["word"] if row else None


def get_mastered_sample(n: int = 2) -> list[str]:
    """Graduated words that are due for a re-test, so they don't creep back.

    Due means resting for the interval its review count earns (see
    REVIEW_INTERVALS_DAYS). A word that isn't due yet is left alone.
    """
    with _connect() as conn:
        rows = conn.execute(
            f"""
            SELECT word FROM words
            WHERE status = 'mastered' AND {_REVIEW_DUE}
            ORDER BY RANDOM() LIMIT ?
            """,
            (n,),
        ).fetchall()
    return [row["word"] for row in rows]


def _review_due(connection: sqlite3.Connection, word: str) -> bool:
    row = connection.execute(
        f"SELECT {_REVIEW_DUE} AS due FROM words WHERE word = ?", (word,)
    ).fetchone()
    return bool(row["due"])


def get_all_words() -> list[dict]:
    """Every tracked word with its counters, worst first. Backs the stats
    endpoint, so the ordering only lives here."""
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT word, attempts, misses, streak, status, source, last_seen
            FROM words
            ORDER BY status, misses DESC, word
            """
        ).fetchall()
    return [dict(row) for row in rows]


def get_word_typos() -> dict[str, list[str]]:
    """Every wrong spelling you've typed for each word, most frequent first.

    From `attempts`, which keeps all of them, rather than `misspellings`, which
    only holds the latest. A skipped word has nothing typed, so it isn't a typo.
    """
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT word, typed
            FROM attempts
            WHERE correct = 0 AND typed != ''
            GROUP BY word, typed
            ORDER BY word, COUNT(*) DESC, typed
            """
        ).fetchall()
    typos: dict[str, list[str]] = {}
    for row in rows:
        typos.setdefault(row["word"], []).append(row["typed"])
    return typos


def get_drill_texts() -> list[tuple[str, str]]:
    """Every Practice sentence and what you typed for it, as saved."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT sentence, typed FROM drills WHERE typed != ''"
        ).fetchall()
    return [(row["sentence"], row["typed"]) for row in rows]


def get_word_misses() -> list[tuple[str, str]]:
    """Wrong words with no saved sentence around them, as (word, typed): Free
    Type's, and the attempts of sessions that saved no drills (One word
    practice). Every other attempt's sentence is in `drills` already, so
    counting it here as well would count it twice."""
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT word, typed FROM free_type_words
            WHERE correct = 0 AND typed != ''
            UNION ALL
            SELECT word, typed FROM attempts
            WHERE correct = 0 AND typed != ''
              AND session_id NOT IN (
                  SELECT session_id FROM drills WHERE session_id IS NOT NULL
              )
            """
        ).fetchall()
    return [(row["word"], row["typed"]) for row in rows]


def record_drill(
    sentence: str,
    typed: str,
    duration_ms: int,
    session_id: int | None = None,
    conn: sqlite3.Connection | None = None,
) -> None:
    """Log one timed sentence. The raw material for words-per-minute, which
    can't be backfilled if we don't capture it as it happens."""
    with _use(conn) as connection:
        connection.execute(
            """
            INSERT INTO drills (sentence, typed, duration_ms, session_id)
            VALUES (?, ?, ?, ?)
            """,
            (sentence, typed, duration_ms, session_id),
        )


def record_punctuation_miss(
    mark: str,
    kind: str,
    sentence: str,
    typed: str,
    conn: sqlite3.Connection | None = None,
) -> None:
    """Log one punctuation miss: which mark, and whether it was missing, extra,
    or the wrong one. A row per miss rather than a counter per mark, so the
    stats tab can show the sentence it happened in."""
    with _use(conn) as connection:
        connection.execute(
            """
            INSERT INTO punctuation_misses (mark, kind, sentence, typed)
            VALUES (?, ?, ?, ?)
            """,
            (mark, kind, sentence, typed),
        )


def get_punctuation_stats() -> list[dict]:
    """Misses per mark, worst first, split into missing, extra, and wrong.

    All-time rather than per-session: the question this answers is "what do I
    keep getting wrong", and one session is too few sentences to say.
    """
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT mark, kind, COUNT(*) AS count
            FROM punctuation_misses
            GROUP BY mark, kind
            """
        ).fetchall()
    by_mark: dict[str, dict] = {}
    for row in rows:
        stat = by_mark.setdefault(
            row["mark"],
            {"mark": row["mark"], "missing": 0, "extra": 0, "wrong": 0, "total": 0},
        )
        stat[row["kind"]] += row["count"]
        stat["total"] += row["count"]
    return sorted(by_mark.values(), key=lambda stat: stat["total"], reverse=True)


def record_free_type_word(word: str, typed: str, correct: bool, duration_ms: int) -> None:
    """One Free Type word, saved the moment it's graded. Its own table, not
    `attempts`: Free Type's words are common ones you mostly know, so mixing
    them in would flatter Practice's accuracy, and record_result would put
    every one of them on the weak list."""
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO free_type_words (word, typed, correct, duration_ms)
            VALUES (?, ?, ?, ?)
            """,
            (word, typed, int(correct), duration_ms),
        )


def get_free_type_stats() -> dict[str, int]:
    """All-time Free Type totals: words, accuracy as a whole percent, and wpm
    by the same five-characters rule as get_typing_stats."""
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT COUNT(*)           AS words,
                   SUM(correct)       AS correct,
                   SUM(LENGTH(typed)) AS chars,
                   SUM(duration_ms)   AS total_ms
            FROM free_type_words
            """
        ).fetchone()
    if not row["words"]:
        return {"words": 0, "accuracy": 0, "avg_wpm": 0}
    return {
        "words": row["words"],
        "accuracy": round(row["correct"] * 100 / row["words"]),
        "avg_wpm": round(row["chars"] * 60000 / (5 * row["total_ms"]))
        if row["total_ms"]
        else 0,
    }


def get_typing_stats(session_id: int | None = None) -> dict[str, int]:
    """Words-per-minute and character accuracy across timed drills, or just one
    session's worth.

    The average is total characters over total time, not the mean of the
    per-sentence rates. Averaging the rates would let a four-word sentence
    count as heavily as a full one, which flatters a fast start. Mistakes
    still count toward wpm; `char_accuracy` is where they show, pooled the
    same way (correct characters over typed characters).

    A "word" is five characters, the standard typing-test convention, so this
    stays comparable to any other wpm number you've seen.

    The session filter is a WHERE clause rather than a second function, so the
    number on the results screen can't drift from the one on the stats tab.
    """
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT COUNT(*)           AS drills,
                   SUM(LENGTH(typed)) AS chars,
                   SUM(correct_chars(sentence, typed)) AS correct,
                   SUM(duration_ms)   AS total_ms
            FROM drills
            WHERE duration_ms > 0
              AND LENGTH(typed) > 0
              AND (? IS NULL OR session_id = ?)
            """,
            (session_id, session_id),
        ).fetchone()

    # A skipped sentence has no time and no text, so it's filtered out above.
    # With every row filtered the SUMs come back NULL, hence the early return.
    if not row["drills"]:
        return {"drills": 0, "avg_wpm": 0, "char_accuracy": 0}

    return {
        "drills": row["drills"],
        "avg_wpm": round(row["chars"] * 60000 / (5 * row["total_ms"])),
        "char_accuracy": round(100 * row["correct"] / row["chars"]),
    }


Opcode = tuple[str, int, int, int, int]


def _practice_diffs() -> list[tuple[str, str, list[Opcode]]]:
    """Every timed Practice sentence and what you typed, both lowercased, with
    the diff between them. The same drills `char_accuracy` counts."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT sentence, typed FROM drills"
            " WHERE duration_ms > 0 AND LENGTH(typed) > 0"
        ).fetchall()
    return [
        (
            row["sentence"].lower(),
            row["typed"].lower(),
            _char_diff(row["sentence"], row["typed"]).get_opcodes(),
        )
        for row in rows
    ]


def get_key_stats() -> list[dict]:
    """Each letter you've missed in Practice, worst miss rate first.

    `misses` out of `seen` (how many times it came up), and `rate` as a whole
    percent. A miss is a letter in the sentence the diff can't match to what you
    typed. An extra key you hit isn't one: there was no letter you were meant
    to press.
    """
    seen: Counter[str] = Counter()
    missed: Counter[str] = Counter()
    for sentence, _, opcodes in _practice_diffs():
        seen.update(char for char in sentence if char in ascii_lowercase)
        for tag, i1, i2, _, _ in opcodes:
            if tag in ("replace", "delete"):
                missed.update(char for char in sentence[i1:i2] if char in ascii_lowercase)

    stats = [
        {
            "key": key,
            "misses": count,
            "seen": seen[key],
            "rate": round(100 * count / seen[key]),
        }
        for key, count in missed.items()
    ]
    return sorted(
        stats, key=lambda stat: (stat["misses"] / stat["seen"], stat["misses"]), reverse=True
    )


def _swaps(sentence: str, typed: str, opcodes: list[Opcode]) -> list[str]:
    """Letter pairs in `sentence` that were typed in the wrong order, as the
    sentence spells them.

    difflib reports a swap one way only: the pair's second letter typed one
    place early (insert), the first letter matched, then the second dropped
    (delete). Ties go to the earliest match in the sentence, which is why the
    first letter is always the one matched.
    """
    # shortcut: a swap next to a repeated letter ("banana" typed "bnaana") reads
    # as a longer move and goes uncounted, upgrade if that turns out to be common
    found: list[str] = []
    for before, (tag, i1, i2, _, _), after in zip(opcodes, opcodes[1:], opcodes[2:]):
        if (
            before[0] == "insert"
            and tag == "equal"
            and after[0] == "delete"
            and i2 - i1 == 1
            and after[2] - after[1] == 1
            and typed[before[3] : before[4]] == sentence[after[1] : after[2]]
        ):
            pair = sentence[i1] + sentence[after[1]]
            if set(pair) <= set(ascii_lowercase):
                found.append(pair)
    return found


def get_swap_stats() -> list[dict]:
    """Letter pairs you've typed in the wrong order in Practice, worst rate first.

    `swaps` out of `seen` (how many times the pair came up), and `rate` as a
    whole percent. Key stats blame only one letter of a swap, whichever the diff
    happened to drop, so a swapping habit needs its own count.
    """
    seen: Counter[str] = Counter()
    swapped: Counter[str] = Counter()
    for sentence, typed, opcodes in _practice_diffs():
        seen.update(sentence[i : i + 2] for i in range(len(sentence) - 1))
        swapped.update(_swaps(sentence, typed, opcodes))

    stats = [
        {
            "pair": pair,
            "swaps": count,
            "seen": seen[pair],
            "rate": round(100 * count / seen[pair]),
        }
        for pair, count in swapped.items()
    ]
    return sorted(
        stats, key=lambda stat: (stat["swaps"] / stat["seen"], stat["swaps"]), reverse=True
    )


def record_result(
    word: str,
    typed: str,
    correct: bool,
    session_id: int | None = None,
    conn: sqlite3.Connection | None = None,
) -> None:
    """Log a raw attempt and roll the word's stats forward."""
    word = word.strip().lower()
    with _use(conn) as connection:
        connection.execute(
            """
            INSERT INTO attempts (word, typed, correct, session_id)
            VALUES (?, ?, ?, ?)
            """,
            (word, typed, int(correct), session_id),
        )
        row = connection.execute(
            "SELECT * FROM words WHERE word = ?", (word,)
        ).fetchone()
        if row is None:
            # A generated word we weren't tracking yet — start tracking it.
            connection.execute(
                "INSERT INTO words (word, source) VALUES (?, 'session')", (word,)
            )
            row = connection.execute(
                "SELECT * FROM words WHERE word = ?", (word,)
            ).fetchone()

        attempts = row["attempts"] + 1
        misses = row["misses"] + (0 if correct else 1)
        streak = row["streak"] + 1 if correct else 0
        status = row["status"]
        reviews = row["reviews"]
        if status == "ignored":
            pass  # still logged, but only add_word(source="user") revives it
        elif status == "mastered" and correct:
            # A re-test is one sitting, but the same word can be a target in
            # several sentences of it. Only the first, while the word is due,
            # counts as passing; by the next one its last_seen is just now.
            if _review_due(connection, word):
                reviews += 1  # passed a re-test: rest longer next time
        elif correct and streak >= MASTERY_STREAK:
            status = "mastered"
            reviews = 0
        elif not correct:
            status = "drilling"  # a miss pulls a word back into rotation
            reviews = 0

        connection.execute(
            """
            UPDATE words
            SET attempts = ?, misses = ?, streak = ?, status = ?, reviews = ?,
                last_seen = datetime('now')
            WHERE word = ?
            """,
            (attempts, misses, streak, status, reviews, word),
        )


def write_session_transcript(
    drills: list[dict], new_words: list[dict], session_id: int
) -> Path:
    """Write one markdown file per session into sessions/ as a running history.

    `drills` is a list of
    {"sentence", "typed", "words": [{"word", "typed", "correct"}]}. Each session
    gets its own timestamped file (the session id keeps two submits in the same
    second apart) so the folder builds up a full history.
    """
    now = datetime.now()
    sessions_dir = active_profile().sessions
    sessions_dir.mkdir(parents=True, exist_ok=True)
    path = sessions_dir / f"{now:%Y-%m-%d_%H%M%S}_s{session_id}.md"

    lines = [f"# Session {now:%Y-%m-%d %H:%M:%S}", ""]
    for i, drill in enumerate(drills, start=1):
        lines.append(f"## Drill {i}")
        lines.append(f"Prompt: {drill['sentence']}")
        lines.append(f"Typed:  {drill['typed']}")
        targets = []
        for word in drill["words"]:
            mark = "✓" if word["correct"] else f"✗ (typed \"{word['typed']}\")"
            targets.append(f"{word['word']} {mark}")
        lines.append("Targets: " + (", ".join(targets) if targets else "none"))
        lines.append("")

    if new_words:
        lines.append("## Added to your list")
        for w in new_words:
            lines.append(f"- {w['word']}: {w['reason']}")
        lines.append("")

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def finish_session(
    session_id: int, new_words: list[dict], conn: sqlite3.Connection | None = None
) -> None:
    """Record the words a session earned, so a past session pulled up from the
    Stats tab shows the same additions the results screen showed live."""
    with _use(conn) as connection:
        for w in new_words:
            connection.execute(
                "INSERT INTO session_new_words (session_id, word, reason) VALUES (?, ?, ?)",
                (session_id, w["word"], w["reason"]),
            )


def list_sessions() -> list[dict]:
    """Every session that produced at least one attempt, most recent first.
    A session opened and quit on the first sentence has nothing to show, so
    it's excluded rather than showing up as an empty row in the dropdown."""
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT s.id, s.started_at
            FROM sessions s
            JOIN attempts a ON a.session_id = s.id
            ORDER BY s.id DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def get_daily_progress() -> list[dict]:
    """One row per day you practiced, oldest first, for the Stats charts.

    A day is the local date a session started on, so several sittings in one day
    are one point. Accuracy and wpm are pooled over the whole day, wpm the same
    way as `get_typing_stats` (total characters over total time). A day with
    attempts but no timed drill has `wpm` None rather than a made-up zero.

    The two tables are totalled per session before they meet, because joining
    attempts to drills directly would multiply every row by the other's count.
    """
    with _connect() as conn:
        rows = conn.execute(
            """
            WITH attempt_totals AS (
                SELECT session_id, COUNT(*) AS attempts, SUM(correct) AS correct
                FROM attempts
                GROUP BY session_id
            ),
            drill_totals AS (
                SELECT session_id,
                       SUM(LENGTH(typed)) AS chars,
                       SUM(duration_ms)   AS total_ms
                FROM drills
                WHERE duration_ms > 0 AND LENGTH(typed) > 0
                GROUP BY session_id
            )
            SELECT date(s.started_at, 'localtime') AS day,
                   SUM(a.attempts) AS attempts,
                   SUM(a.correct)  AS correct,
                   SUM(d.chars)    AS chars,
                   SUM(d.total_ms) AS total_ms
            FROM sessions s
            JOIN attempt_totals a ON a.session_id = s.id
            LEFT JOIN drill_totals d ON d.session_id = s.id
            GROUP BY day
            ORDER BY day
            """
        ).fetchall()

    return [
        {
            "day": row["day"],
            "accuracy": round(100 * row["correct"] / row["attempts"]),
            "wpm": (
                round(row["chars"] * 60000 / (5 * row["total_ms"]))
                if row["total_ms"]
                else None
            ),
        }
        for row in rows
    ]


def get_session_detail(session_id: int) -> dict | None:
    """The full recap for one past session, reconstructed from the DB in the
    same shape the results screen already renders live after finishing."""
    with _connect() as conn:
        session = conn.execute(
            "SELECT id, started_at FROM sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
        if session is None:
            return None
        words = conn.execute(
            "SELECT word, typed, correct FROM attempts WHERE session_id = ? ORDER BY id",
            (session_id,),
        ).fetchall()
        new_words = conn.execute(
            "SELECT word, reason FROM session_new_words WHERE session_id = ? ORDER BY id",
            (session_id,),
        ).fetchall()

    return {
        "id": session["id"],
        "started_at": session["started_at"],
        "words": [
            {"word": w["word"], "typed": w["typed"], "correct": bool(w["correct"])}
            for w in words
        ],
        "new_words": [dict(w) for w in new_words],
        "typing": get_typing_stats(session_id),
    }
