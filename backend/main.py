"""
FastAPI app wiring the local trainer together.
"""

from __future__ import annotations

import difflib
import logging
import random
import re
import sqlite3
from collections import Counter
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from starlette.types import ASGIApp, Receive, Scope, Send
from wordfreq import top_n_list

from backend import agent, db, test_agent
from backend.agent import normalize, strip_marks

logger = logging.getLogger(__name__)


def generate_or_502(make):
    """Run a generator call; turn a provider failure (missing key, Ollama down,
    refusal) into a 502 the frontend can show, not a bare 500."""
    try:
        return make()
    except RuntimeError as e:
        # agent.py writes these messages for the user (missing key, Ollama down,
        # refusal), so they're safe to show as they are.
        raise HTTPException(status_code=502, detail=f"Could not generate sentences: {e}")
    except Exception:
        # Anything else is an SDK or parsing error whose text can carry raw
        # response bodies, so it stays in the log.
        logger.exception("sentence generation failed")
        raise HTTPException(
            status_code=502,
            detail="Could not generate sentences. Check the backend log.",
        )


def agent_for(profile: str):
    """Testing gets canned sentences: same shapes, no Claude, so a session
    starts instantly instead of after a 20-second wait."""
    return test_agent if profile == "testing" else agent


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Both worlds get built at boot, so picking "testing" for the first time
    # lands on a seeded word list instead of an empty one.
    for name in db.PROFILES:
        db.use_profile(name)
        db.backup_daily()  # before init_db, so a bad schema patch can be undone
        db.init_db()
        for path in db.active_profile().seeds:
            db.seed_from_file(path)
    yield


# No CORS middleware: the Vite dev server proxies /api through to here, so every
# request arrives same-origin as far as the browser is concerned. The frontend's
# port is no longer this module's business.
app = FastAPI(title="Typing Practice", lifespan=lifespan)


async def use_profile(x_profile: Annotated[str, Header()] = db.DEFAULT_PROFILE) -> str:
    """Bind this request to the profile the frontend picked on the way in.

    Async on purpose: it has to run in the request's own context for the
    contextvar to still be set by the time the endpoint reads it.
    """
    try:
        db.use_profile(x_profile)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"unknown profile: {x_profile}")
    return x_profile


# Every endpoint that touches the database takes this. There is no way to reach
# it without having said which world you're in.
Profile = Annotated[str, Depends(use_profile)]


class ModelChoice(BaseModel):
    provider: str
    model: str


@app.get("/models")
def get_models():
    """The Models tab: every model you can pick, and the one in use now."""
    return {"active": agent.active._asdict(), "providers": agent.list_models()}


@app.put("/models/active")
def set_active_model(payload: ModelChoice):
    """Pick the model that writes sentences from the next session on."""
    try:
        agent.use_model(payload.provider, payload.model)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return agent.active._asdict()


# One word and nothing else: no spaces, commas, periods or digits. The
# apostrophe and hyphen are allowed because they appear inside real words
# ("can't", "well-known"), but not at the start, so punctuation alone can't get
# through. Capitals aren't rejected — db.add_word lowercases, same as it does
# for the seed files, so "Necessary" is stored as "necessary" rather than
# bounced back at you.
WORD_PATTERN = re.compile(r"^[a-z][a-z'-]*$")
MAX_WORD_LENGTH = 40

# Matches the frontend's board (six by ten), so the cap and the thing that
# displays it can't disagree. Seeding bypasses the cap, so a seed list longer
# than 60 still loads.
MAX_WEAK_WORDS = 60


def list_is_full(conn: sqlite3.Connection | None = None) -> bool:
    """Whether the weak list is at its cap. Every way a word gets onto it asks
    this live, because one session can fill the last slot partway through.
    Mid-transaction, pass its connection or the count misses what it just added."""
    return db.count_drilling_words(conn) >= MAX_WEAK_WORDS


# Free Type draws from the most common English words by measured usage, not from
# a dictionary and not from a list anybody hand-picked. Both length bounds are
# about the board: nobody misspells "have", and a long word makes a row of them
# lopsided. That costs 11 words out of ~1400. Reusing WORD_PATTERN is what
# guarantees a word this serves can survive the round trip back through
# POST /words.
MIN_FREE_TYPE_LENGTH = 5
MAX_FREE_TYPE_LENGTH = 11
# Longer than one screen on purpose, and it grows downward: six to a row either
# way, so this is twenty rows rather than ten. A word you miss is dealt back in
# five slots ahead, so reaching three strikes needs about ten slots of runway
# after the first miss. At sixty, missing something late in the board meant it
# could never get there, and the next board is sixty fresh words out of ~1400,
# so it wasn't coming back that way either.
FREE_TYPE_BOARD = 120
FREE_TYPE_POOL = [
    word
    for word in top_n_list("en", 2000, ascii_only=True)
    if MIN_FREE_TYPE_LENGTH <= len(word) <= MAX_FREE_TYPE_LENGTH
    and WORD_PATTERN.match(word)
]


# What it takes for a word you typed wrong to start counting against you. No
# length floor on purpose: three strikes already filters out the one-off slip.
# Add one back only if the misspellings table fills with words you type fine.
MISSPELL_STRIKES = 3 # how many times to misspell a word before it gets added to weak words
MAX_MISSPELL_EDITS = 2 # set to avoid counting a different word as a misspell
REPEATED_TYPO_MIN = 2 # how many times the exact same typo has to happen to show on stats


def _within_edits(typed: str, expected: str, cap: int) -> bool:
    """Levenshtein distance between the two words, but only asked <= cap.

    Bailing out at `cap` is what keeps this honest on a word substitution: two
    unrelated words stop being compared after three rows instead of being scored
    in full.
    """
    if abs(len(typed) - len(expected)) > cap:
        return False

    previous = list(range(len(expected) + 1))
    for i, typed_char in enumerate(typed, start=1):
        current = [i]
        for j, expected_char in enumerate(expected, start=1):
            current.append(
                min(
                    previous[j] + 1,  # deletion
                    current[j - 1] + 1,  # insertion
                    previous[j - 1] + (typed_char != expected_char),  # substitution
                )
            )
        if min(current) > cap:
            return False
        previous = current
    return previous[-1] <= cap


def _tokens(text: str) -> list[tuple[str, str]]:
    """(as typed, without its edge punctuation) for each token that has a word in
    it. A lone dash or a stray period strips to nothing and is left out, so it
    can't be paired with a word. Case is kept, because the wrong case is a miss."""
    pairs = [(raw, strip_marks(raw)) for raw in text.split()]
    return [(raw, word) for raw, word in pairs if word]


def align_words(expected: list[str], typed: list[str]) -> list[int | None]:
    """For each expected word, the index of the typed word that stands for it,
    or None if it was skipped.

    Two words pair up only if they're equal or close enough to be a misspelling
    of each other (MAX_MISSPELL_EDITS). A word typed twice, or left out, is a gap
    rather than a shift, so everything after it still lines up. A gap costs 1 and
    so does a near miss, which means pairing two close words always beats
    skipping both (2), and an exact match (0) beats either.

    Case is ignored here only: "SEPARATE" still stands for "separate", and the
    caller is the one that calls it wrong.
    """
    expected = [word.lower() for word in expected]
    typed = [word.lower() for word in typed]

    def pair_cost(expected_word: str, typed_word: str) -> int | None:
        if expected_word == typed_word:
            return 0
        if _within_edits(typed_word, expected_word, MAX_MISSPELL_EDITS):
            return 1
        return None

    rows, cols = len(expected), len(typed)
    cost = [[0] * (cols + 1) for _ in range(rows + 1)]
    for i in range(1, rows + 1):
        cost[i][0] = i
    for j in range(1, cols + 1):
        cost[0][j] = j
    for i in range(1, rows + 1):
        for j in range(1, cols + 1):
            best = min(cost[i - 1][j], cost[i][j - 1]) + 1
            paired = pair_cost(expected[i - 1], typed[j - 1])
            if paired is not None:
                best = min(best, cost[i - 1][j - 1] + paired)
            cost[i][j] = best

    matched: list[int | None] = [None] * rows
    i, j = rows, cols
    while i > 0 and j > 0:
        paired = pair_cost(expected[i - 1], typed[j - 1])
        if paired is not None and cost[i][j] == cost[i - 1][j - 1] + paired:
            matched[i - 1] = j - 1
            i -= 1
            j -= 1
        elif cost[i][j] == cost[i - 1][j] + 1:
            i -= 1
        else:
            j -= 1
    return matched


def grade_drill(sentence: str, typed: str, target_words: list[str]) -> list[WordResult]:
    """How each target word in `sentence` went, in sentence order.

    `typed` on a result is the word as you typed it, punctuation and all. A
    target you skipped comes back with nothing typed and counts as a miss, and
    so does one typed in the wrong case.
    """
    expected = _tokens(sentence)
    typed_tokens = _tokens(typed)
    matched = align_words(
        [word for _, word in expected], [word for _, word in typed_tokens]
    )
    targets = {normalize(word) for word in target_words}

    results: list[WordResult] = []
    for (_, word), index in zip(expected, matched):
        if word.lower() not in targets:
            continue
        raw, attempt = typed_tokens[index] if index is not None else ("", "")
        results.append(
            WordResult(word=word.lower(), typed=raw, correct=attempt == word)
        )
    return results


def find_misspellings(sentence: str, typed: str) -> list[tuple[str, str]]:
    """Words in `sentence` you typed wrong, spelling or case, as
    (word, what_you_typed) pairs.

    Only words that pair up with something close to them can be misspelled: a
    word you skipped, or replaced with a different word, is not a typo.
    """
    expected = [word for _, word in _tokens(sentence)]
    typed_words = [word for _, word in _tokens(typed)]

    found: list[tuple[str, str]] = []
    for word, index in zip(expected, align_words(expected, typed_words)):
        if index is None or not WORD_PATTERN.match(word.lower()):
            continue
        if typed_words[index] != word:
            found.append((word.lower(), typed_words[index]))
    return found


def repeated_typos() -> list[dict]:
    """The same wrong spelling of the same word, made REPEATED_TYPO_MIN times or
    more, most often first. Counted from what's already saved, so sessions from
    before this existed count too."""
    misses = db.get_word_misses()
    for sentence, typed in db.get_drill_texts():
        misses.extend(find_misspellings(sentence, typed))
    counts: Counter[tuple[str, str]] = Counter()
    for word, typed in misses:
        # A miss on case alone normalizes to the word: a miss, but not a spelling
        typo = normalize(typed)
        if typo and typo != word:
            counts[(word, typo)] += 1
    return [
        {"word": word, "typed": typo, "times": times}
        for (word, typo), times in counts.most_common()
        if times >= REPEATED_TYPO_MIN
    ]


# What a punctuation miss gets filed under. Names rather than the characters
# themselves, so the stats tab can say "comma" instead of ",". A mark that isn't
# listed is filed under its own character.
MARK_NAMES = {
    ".": "period",
    ",": "comma",
    ";": "semicolon",
    ":": "colon",
    "-": "hyphen",
    "'": "apostrophe",
    '"': "quotation mark",
    "?": "question mark",
    "!": "exclamation mark",
    "(": "parenthesis",
    ")": "parenthesis",
}


def _slot_name(char: str) -> str | None:
    """What this character counts as: "space", a mark name, or None for a letter
    or digit, which this mode doesn't grade."""
    if char.isspace():
        return "space"
    if char.isalnum():
        return None
    return MARK_NAMES.get(char, char)


def _classify_pair(expected: str, typed: str) -> list[tuple[str, str]]:
    """One expected character against the one typed in its place."""
    if expected.isalpha() and typed.isalpha():
        if expected.lower() != typed.lower():
            return []  # a letter typo, which is Practice's business
        return [("capital", "missing" if expected.isupper() else "extra")]
    expected_name, typed_name = _slot_name(expected), _slot_name(typed)
    if expected_name and typed_name:
        if "space" not in (expected_name, typed_name):
            return [(expected_name, "wrong")]  # a mark, but not the right one
        # A space where a mark goes, or a mark where a space goes: one miss,
        # filed under the mark. The space is only there because of it.
        if typed_name == "space":
            return [(expected_name, "missing")]
        return [(typed_name, "extra")]
    misses = []
    if expected_name:
        misses.append((expected_name, "missing"))
    if typed_name:
        misses.append((typed_name, "extra"))
    return misses


def find_punctuation_misses(sentence: str, typed: str) -> list[tuple[str, str]]:
    """Where `typed` departs from `sentence` in punctuation, case, or spacing.

    Returned as (mark, kind) pairs: ("comma", "missing"), ("capital", "extra"),
    ("space", "extra"). A character-level diff rather than the word alignment
    the spelling grader uses, because the misses here are the very
    things that break a word split: a space before a period is a token of its
    own. Letter typos fall out of the diff untouched, they're Practice's job.
    """
    typed = typed.strip()
    found: list[tuple[str, str]] = []
    matcher = difflib.SequenceMatcher(None, sentence, typed)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        expected_run, typed_run = sentence[i1:i2], typed[j1:j2]
        # Same length is the only case where pairing characters up means
        # anything, and the one that catches a capital typed lowercase.
        if tag == "replace" and len(expected_run) == len(typed_run):
            for pair in zip(expected_run, typed_run):
                found.extend(_classify_pair(*pair))
            continue
        for char in expected_run:
            if name := _slot_name(char):
                found.append((name, "missing"))
        for char in typed_run:
            if name := _slot_name(char):
                found.append((name, "extra"))
    return found


MASTERY_STEPS = 100  # how many steps fill a mark's bar on the Progress tab
# The marks the Progress tab tracks, in the order it shows them
MASTERY_MARKS = [
    "period",
    "comma",
    "apostrophe",
    "question mark",
    "exclamation mark",
    "quotation mark",
    "hyphen",
    "colon",
    "semicolon",
    "parenthesis",
    "capital",
]


Typed = list[tuple[str, str]]  # db.get_graded_sentences(), read once per request


def punctuation_mastery(sentences: Typed) -> list[dict]:
    """Each mark's bar, from every sentence in the order you typed them: +1 for
    each one typed right, -1 for each miss, kept between 0 and MASTERY_STEPS.
    A wrong mark counts against the one that belonged there, an extra one
    against itself."""
    steps = dict.fromkeys(MASTERY_MARKS, 0)
    for sentence, typed in sentences:
        misses = find_punctuation_misses(sentence, typed)
        missed = Counter(mark for mark, _ in misses)
        # Of the marks the sentence had, the ones you didn't type right
        dropped = Counter(mark for mark, kind in misses if kind != "extra")
        seen = Counter(_slot_name(char) for char in sentence)
        seen["capital"] = sum(char.isupper() for char in sentence)
        for mark in MASTERY_MARKS:
            right = max(0, seen[mark] - dropped[mark])
            steps[mark] = min(MASTERY_STEPS, max(0, steps[mark] + right - missed[mark]))
    return [{"mark": mark, "steps": steps[mark]} for mark in MASTERY_MARKS]


PHRASE_STEPS = 20  # how many steps fill one phrase length's bar
MIN_PHRASE_WORDS = 3  # anything shorter isn't a phrase, like Free Type's single words
MAX_PHRASE_PENALTY = 3  # the most one sentence can cost, however many words went wrong


def _word_results(sentence: str, typed: str) -> list[tuple[str, bool]]:
    """Each of the sentence's words, and whether you typed it right. One you
    misspelled, skipped, or typed in the wrong case is wrong."""
    expected = [word for _, word in _tokens(sentence)]
    typed_words = [word for _, word in _tokens(typed)]
    matched = align_words(expected, typed_words)
    return [
        (word, index is not None and typed_words[index] == word)
        for word, index in zip(expected, matched)
    ]


def phrase_mastery(sentences: Typed) -> list[dict]:
    """One bar per sentence length in words, from every sentence in the order
    you typed them: +1 for a sentence with every word right, -1 for each wrong
    word up to MAX_PHRASE_PENALTY, kept between 0 and PHRASE_STEPS. Punctuation
    doesn't count here, it has its own bars. Every length from MIN_PHRASE_WORDS
    to the longest you've typed is listed, so a length you've never typed shows
    empty."""
    steps: dict[int, int] = {}
    for sentence, typed in sentences:
        results = _word_results(sentence, typed)
        length = len(results)
        if length < MIN_PHRASE_WORDS:
            continue
        wrong = sum(not right for _, right in results)
        change = 1 if wrong == 0 else -min(wrong, MAX_PHRASE_PENALTY)
        steps[length] = min(PHRASE_STEPS, max(0, steps.get(length, 0) + change))
    if not steps:
        return []
    return [
        {"words": length, "steps": steps.get(length, 0)}
        for length in range(MIN_PHRASE_WORDS, max(steps) + 1)
    ]


WORD_STEPS = 100  # how many steps fill one word length's bar
MIN_WORD_LETTERS = 3  # "a", "to" and the like are too short to say anything
MAX_WORD_LETTERS = 12  # longer words are rare, so they share the last bar


def word_mastery(sentences: Typed) -> list[dict]:
    """One bar per word length in letters, from every word you've typed in
    Practice, Punctuation and Free Type, in order: +1 for each word typed right,
    -1 for each one misspelled or skipped, kept between 0 and WORD_STEPS. Its
    own count, apart from the weak word list and its streaks."""
    steps = dict.fromkeys(range(MIN_WORD_LETTERS, MAX_WORD_LETTERS + 1), 0)
    for sentence, typed in sentences:
        for word, right in _word_results(sentence, typed):
            letters = min(sum(char.isalpha() for char in word), MAX_WORD_LETTERS)
            if letters < MIN_WORD_LETTERS:
                continue
            change = 1 if right else -1
            steps[letters] = min(WORD_STEPS, max(0, steps[letters] + change))
    return [{"letters": letters, "steps": count} for letters, count in steps.items()]


# Generous bounds, there only so one request can't carry an absurd amount of text
# or drills into the grader. A real sentence is a few hundred characters.
MAX_TEXT_LENGTH = 2000
MAX_DRILLS_PER_SUBMIT = 100
MAX_DRILL_MS = 24 * 60 * 60 * 1000


class WordResult(BaseModel):
    word: str = Field(max_length=MAX_TEXT_LENGTH)
    typed: str = Field(max_length=MAX_TEXT_LENGTH)
    correct: bool


class DrillResult(BaseModel):
    sentence: str = Field(max_length=MAX_TEXT_LENGTH)
    typed: str = Field(max_length=MAX_TEXT_LENGTH)
    duration_ms: int = 0
    # Which words the sentence was written to drill. The frontend only reports
    # what you typed; grading happens here, once, in grade_drill.
    target_words: list[Annotated[str, Field(max_length=MAX_TEXT_LENGTH)]] = Field(
        max_length=MAX_TEXT_LENGTH
    )

    @field_validator("duration_ms")
    @classmethod
    def _untimed_if_impossible(cls, value: int) -> int:
        """A negative time, or one past a day, is a bad timer (a start time of 0
        gives 1.7 trillion ms), not a sentence. Treated as untimed, which the wpm
        sums skip, instead of wrecking the average or overflowing SQLite's integer
        and failing the whole submit. The sentence is still graded."""
        return value if 0 <= value <= MAX_DRILL_MS else 0


class ResultsPayload(BaseModel):
    results: list[DrillResult] = Field(max_length=MAX_DRILLS_PER_SUBMIT)
    # One word practice: only the drilled word's streak and the session itself
    # are kept, no wpm or accuracy, and no other word is watched
    one_word: bool = False


class WordPayload(BaseModel):
    word: str


# Ten minutes on one word is a tab left open, not typing; it would drag wpm down for good.
MAX_FREE_TYPE_WORD_MS = 10 * 60 * 1000


class FreeTypeWordResult(BaseModel):
    word: str = Field(min_length=1, max_length=MAX_WORD_LENGTH, pattern=WORD_PATTERN.pattern)
    typed: str = Field(max_length=100)
    correct: bool
    duration_ms: int = Field(ge=0, le=MAX_FREE_TYPE_WORD_MS)


class PunctuationDrillResult(BaseModel):
    sentence: str = Field(max_length=MAX_TEXT_LENGTH)
    typed: str = Field(max_length=MAX_TEXT_LENGTH)


class PunctuationResultsPayload(BaseModel):
    results: list[PunctuationDrillResult] = Field(max_length=MAX_DRILLS_PER_SUBMIT)


# A fallback session: lines of this many words, every word in each of this many rounds
FALLBACK_LINE_WORDS = 4
FALLBACK_ROUNDS = 2


def fallback_drills(words: list[str]) -> list[agent.Drill]:
    """A session from the words alone, for when the model can't write sentences.

    Each round is shuffled on its own, so a line never holds the same word twice.
    """
    drills: list[agent.Drill] = []
    for _ in range(FALLBACK_ROUNDS):
        order = random.sample(words, len(words))
        for start in range(0, len(order), FALLBACK_LINE_WORDS):
            line = order[start : start + FALLBACK_LINE_WORDS]
            drills.append(agent.Drill(sentence=" ".join(line), target_words=line))
    return drills


# A repeat session: one weak word, in every one of this many sentences
REPEAT_SENTENCES = 10


@app.get("/drills")
def get_drills(profile: Profile, repeat: bool = False):
    """Session start: pick the weakest words and generate sentences for them.
    With `repeat`, one random weak word instead, in every sentence.

    Testing skips the word list entirely. There's nothing to be weak at in a
    profile you throw away, so it goes straight to the canned sentences.
    """
    if profile == "testing":
        generated = test_agent.generate_drills()
        return {"drills": [d.model_dump() for d in generated.drills]}

    if repeat:
        word = db.get_random_drilling_word()
        words = [word] if word else []
    else:
        # Roughly one target per sentence. Cram more in and the generator has to
        # double them up, which is what makes a practice sentence read like one.
        words = db.get_drilling_words(limit=7) + db.get_mastered_sample(1)
    if not words:
        return {"drills": []}
    if repeat:
        make = partial(agent.generate_word_drills, words[0], REPEAT_SENTENCES)
    else:
        make = partial(agent.generate_drills, words, len(words))
    try:
        generated = generate_or_502(make)
    except HTTPException as e:
        # Ollama down, no key, nothing usable: the words alone still make a session
        return {
            "drills": [d.model_dump() for d in fallback_drills(words)],
            "fallback": f"{e.detail} Practicing your words on their own instead.",
        }
    return {"drills": [d.model_dump() for d in generated.drills]}


@app.get("/punctuation-drills")
def get_punctuation_drills(profile: Profile):
    """Punctuation session start: one sentence per feature, no word list involved.

    The marks you've missed most steer which features come up. Two misses is the
    floor, so one slip doesn't earn a mark a seat, and three marks is enough to
    lean on without the session turning into one thing. Marks with no feature
    behind them (a stray space, a dropped period) still show on the stats tab,
    there's just no sentence to write for them.
    """
    drillable = {mark for mark, _ in agent.PUNCTUATION_FEATURES}
    weak = [
        stat["mark"]
        for stat in db.get_punctuation_stats()
        if stat["total"] >= 2 and stat["mark"] in drillable
    ][:3]
    generated = generate_or_502(
        lambda: agent_for(profile).generate_punctuation_drills(weak)
    )
    return {"drills": [d.model_dump() for d in generated.drills]}


@app.get("/free-words")
def get_free_words(profile: Profile):
    """Free Type: common words to fish for weaknesses you don't know about yet.

    Words already on your list are filtered out. Re-drilling a known weak word is
    what Practice is for; this mode is only looking for new ones. Nothing here
    writes: a word only earns its place by being missed three times, and the
    frontend adds it through POST /words like any other.
    """
    known = {row["word"] for row in db.get_all_words()}
    pool = [word for word in FREE_TYPE_POOL if word not in known]
    return {"words": random.sample(pool, min(FREE_TYPE_BOARD, len(pool)))}


@app.post("/words")
def add_practice_word(payload: WordPayload, profile: Profile):
    """Add a word you want to practice, from the Words tab.

    Validation lives here rather than in db.py because the rules are about what
    a person is allowed to type into a box, and the answer to breaking one is an
    HTTP 400. Storage stays unopinionated: seeded words and the ones a session
    earns go in through the same door without passing this check.
    """
    # The grader saves attempts under the normalized word, so "dogs'" kept as typed
    # would never get one
    word = normalize(payload.word)
    if not word:
        raise HTTPException(status_code=400, detail="Type a word first.")
    if len(word) > MAX_WORD_LENGTH:
        raise HTTPException(
            status_code=400,
            detail=f"Keep it under {MAX_WORD_LENGTH} characters.",
        )
    if not WORD_PATTERN.match(word):
        raise HTTPException(
            status_code=400,
            detail="One word only — letters, apostrophes and hyphens.",
        )
    # Free Type adds through here too, so a word earning its third miss hits the
    # same ceiling rather than sneaking past it.
    if list_is_full():
        raise HTTPException(
            status_code=400,
            detail=(
                f"Your list is full at {MAX_WEAK_WORDS} words. "
                "Master a few before adding more."
            ),
        )

    # `added` is False when the word was already tracked. Not an error: you
    # asked for it to be on the list and it is, so the UI says so and moves on.
    return {"word": word, "added": db.add_word(word, source="user")}


@app.delete("/words/{word}")
def remove_practice_word(word: str, profile: Profile):
    """Take a word off the list. It's marked ignored, not deleted, so seeding
    doesn't bring it back; adding it again from the Words tab does."""
    if not db.ignore_word(word):
        raise HTTPException(status_code=404, detail="word not found")
    return {"word": word.strip().lower(), "removed": True}


@app.get("/stats")
def get_stats(profile: Profile):
    """Everything the stats tab shows: per-word counters, typing speed, the
    typos you repeat, and the punctuation you keep missing."""
    typos = db.get_word_typos()
    return {
        "words": [{**w, "typos": typos.get(w["word"], [])} for w in db.get_all_words()],
        "repeated_typos": repeated_typos(),
        "typing": db.get_typing_stats(),
        "punctuation": db.get_punctuation_stats(),
        "free_type": db.get_free_type_stats(),
    }


@app.post("/free-type-words")
def save_free_type_word(payload: FreeTypeWordResult, profile: Profile):
    """One graded Free Type word. Graded on the frontend, like the board itself."""
    db.record_free_type_word(payload.word, payload.typed, payload.correct, payload.duration_ms)
    return {"saved": True}


@app.post("/results")
def submit_results(payload: ResultsPayload, profile: Profile):
    """Session end: all bookkeeping, no model call."""
    # One POST is one sitting, so the session boundary is already here in the
    # request. Nothing has to infer it from timestamps later.
    if not payload.results:
        return {"new_words": []}
    tracked = {row["word"] for row in db.get_all_words()}
    earned: list[dict] = []

    transcript: list[dict] = []

    # Every row of the sitting goes in one transaction. A failure partway through
    # rolls all of it back, so the retry that follows a failed submit starts from
    # nothing instead of doubling whatever got in before the failure.
    with db.transaction() as conn:
        session_id = db.start_session(conn)

        for drill in payload.results:
            if not payload.one_word:
                db.record_drill(
                    drill.sentence, drill.typed, drill.duration_ms, session_id, conn=conn
                )
            graded = grade_drill(drill.sentence, drill.typed, drill.target_words)
            transcript.append(
                {
                    "sentence": drill.sentence,
                    "typed": drill.typed,
                    "words": [word.model_dump() for word in graded],
                }
            )
            for word in graded:
                # record_result starts tracking a word it hasn't seen, so a string
                # that POST /words would refuse never gets in this way either, and
                # neither does a word that would go past the cap
                if len(word.word) > MAX_WORD_LENGTH or not WORD_PATTERN.match(
                    word.word
                ):
                    continue
                if word.word not in tracked and list_is_full(conn):
                    continue
                db.record_result(
                    word.word, word.typed, word.correct, session_id, conn=conn
                )
                tracked.add(word.word)

            if payload.one_word:
                continue
            # Every other word in the sentence. The graded ones above are already
            # on your list; these are the ones nothing was watching, and three
            # misses is what puts one on it.
            for word, attempt in find_misspellings(drill.sentence, drill.typed):
                if word in tracked:
                    continue
                if db.record_misspelling(word, attempt, conn=conn) < MISSPELL_STRIKES:
                    continue
                # The count stays, so the word joins once mastering one frees a slot
                if list_is_full(conn):
                    continue
                db.add_word(word, source="performance", conn=conn)
                db.clear_misspelling(word, conn=conn)
                tracked.add(word)
                earned.append(
                    {
                        "word": word,
                        "reason": f"you've typed it wrong {MISSPELL_STRIKES} times, "
                        f"most recently as '{attempt}'",
                    }
                )

        db.finish_session(session_id, earned, conn=conn)
    # Every row above is committed by now, so a transcript that can't be written
    # must not fail the request: the retry would record the whole session twice.
    try:
        db.write_session_transcript(transcript, earned, session_id)
    except OSError:
        logger.exception("could not write the transcript for session %s", session_id)
    return {"new_words": earned}


@app.post("/punctuation-results")
def submit_punctuation_results(payload: PunctuationResultsPayload, profile: Profile):
    """Punctuation session end: save every sentence and file every miss, no
    model call.

    Nothing here touches words, wpm, transcripts, or the sessions table: a
    punctuation session is its own thing and its rows live in their own tables.
    """
    # One transaction for the whole sitting, like /results: a failure partway
    # through rolls every miss back, so the retry doesn't file the first ones twice.
    with db.transaction() as conn:
        for drill in payload.results:
            db.record_punctuation_drill(drill.sentence, drill.typed, conn=conn)
            for mark, kind in find_punctuation_misses(drill.sentence, drill.typed):
                db.record_punctuation_miss(
                    mark, kind, drill.sentence, drill.typed, conn=conn
                )
    return {"saved": True}


@app.get("/sessions")
def list_sessions(profile: Profile):
    """Every past session, most recent first, for the Stats tab dropdown."""
    return {"sessions": db.list_sessions()}


@app.get("/progress")
def get_progress(profile: Profile):
    """Accuracy and wpm per day practiced, oldest first, for the Stats charts."""
    return {"days": db.get_daily_progress()}


@app.get("/mastery")
def get_mastery(profile: Profile):
    """The Progress tab: how far along each punctuation mark's bar is, out of
    `steps`, each word length's, out of `word_steps`, and each phrase length's,
    out of `phrase_steps`."""
    sentences = db.get_graded_sentences()
    return {
        "steps": MASTERY_STEPS,
        "punctuation": punctuation_mastery(sentences),
        "word_steps": WORD_STEPS,
        "words": word_mastery(sentences),
        "phrase_steps": PHRASE_STEPS,
        "phrases": phrase_mastery(sentences),
    }


@app.get("/sessions/{session_id}")
def get_session(session_id: int, profile: Profile):
    """One past session's full recap, for the Stats tab."""
    detail = db.get_session_detail(session_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="session not found")
    return detail


FRONTEND_DIST = db.BASE_DIR / "frontend" / "dist"


class StripApiPrefix:
    """The frontend calls /api/stats and the dev server's proxy drops the /api. With no dev server in front, this does
    the same, so one `pnpm build` serves from the backend alone."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket") and scope["path"].startswith("/api/"):
            scope = {**scope, "path": scope["path"][4:], "raw_path": scope.get("raw_path", b"")[4:]}
        await self.app(scope, receive, send)


def serve_frontend(application: FastAPI, dist: Path) -> bool:
    """Serve a built frontend (`pnpm build`) from `/` on the same port as the API. Does nothing if it isn't built.

    Registered after every route so the API wins any path both could answer.
    """
    if not (dist / "index.html").is_file():
        return False
    application.add_middleware(StripApiPrefix)
    application.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    return True


serve_frontend(app, FRONTEND_DIST)
