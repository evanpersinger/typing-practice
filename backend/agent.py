"""The one model call in the app: writing a session's practice sentences.

Nothing here touches the keystroke loop, the app only calls this at session
start. LLM_PROVIDER in .env picks which provider runs it when the server starts,
and `use_model` switches it from then on.
"""

from __future__ import annotations

import json
import logging
import os
import random
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import cache
from pathlib import Path
from typing import Any, NamedTuple, TypeVar

import requests
from anthropic import Anthropic
from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")  # picks up LLM_PROVIDER and both API keys

logger = logging.getLogger(__name__)

# The cloud models you can switch to, id to display name. Cheapest first, and the
# first one is what LLM_PROVIDER gives you. Local ones aren't listed here because
# Ollama knows what's pulled.
MODELS = {
    "anthropic": {
        "claude-haiku-5-5": "Haiku 5.5",
        "claude-sonnet-5-6": "Sonnet 5.6",
        "claude-opus-5-6": "Opus 5.6",
    },
    "openai": {
        "gpt-6-luna": "GPT-6 Luna",
        "gpt-6.1-terra": "GPT-6.1 Terra",
        "gpt-6.2-sol": "GPT-6.2 Sol",
    },
}

# These models spend output tokens thinking before they write anything, and it
# counts against the cap, so every cloud call gets this much on top of its own.
THINKING_TOKENS = 8000

# The env var each provider's SDK reads its key from. Checked up front so a
# missing key says which one is missing, instead of surfacing as an SDK error
# halfway through a session. Local has no entry: Ollama needs no key at all.
KEY_VARS = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
}


def _ollama_url(host: str) -> str:
    """OLLAMA_HOST as a URL. Ollama reads the same variable, and its own form
    has no scheme and can leave out the port: 127.0.0.1:11434, or 0.0.0.0."""
    if "://" in host:
        return host
    url = f"http://{host or 'localhost'}"
    return url if re.search(r":\d+$", url) else f"{url}:11434"


# Where the local Ollama daemon listens, and which pulled model to ask it for.
# Override either in .env if your setup differs.
OLLAMA_HOST = _ollama_url(os.getenv("OLLAMA_HOST", ""))
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3.5:4b")

# A pulled model with one of these in its name stays off the Models tab, since it
# isn't one to write typing sentences with.
HIDDEN_LOCAL = ("abliterated", "coder", "instruct", "ocr")

# One line per model call, appended here, so what the model actually returned
# can be checked after the fact. Local and gitignored, like typing.db.
LLM_LOG = BASE_DIR / "llm_calls.jsonl"


class ActiveModel(NamedTuple):
    provider: str
    model: str


def _model_from_env() -> ActiveModel:
    """Local is the default, so the app costs nothing to run unless .env opts in
    to a paid provider."""
    provider = os.getenv("LLM_PROVIDER", "local").strip().lower()
    return ActiveModel(provider, next(iter(MODELS.get(provider, {})), OLLAMA_MODEL))


# What the next model call runs on. Not saved anywhere, so a restart always goes
# back to .env and a paid model can't stay on because you forgot about it.
active = _model_from_env()


def _local_models() -> dict[str, str]:
    """The pulled Ollama models that can write text, id to display name. Empty
    when Ollama isn't running."""
    try:
        response = requests.get(f"{OLLAMA_HOST}/api/tags", timeout=5)
        response.raise_for_status()
        pulled = response.json()["models"]
    except requests.exceptions.RequestException:
        return {}
    names = sorted(
        model["name"]
        for model in pulled
        # An older Ollama doesn't report capabilities, so a model without them stays
        if "completion" in model.get("capabilities", ["completion"])
        and not any(word in model["name"] for word in HIDDEN_LOCAL)
    )
    return {name: name for name in names}


def list_models() -> list[dict[str, Any]]:
    """Every provider's models, and whether the provider is `ready`: Ollama has
    something to run, or the key is set. It never says more about a key than that."""
    local = _local_models()
    return [
        {"provider": "local", "ready": bool(local), "models": local},
        *(
            {
                "provider": provider,
                "ready": bool(os.getenv(KEY_VARS[provider])),
                "models": models,
            }
            for provider, models in MODELS.items()
        ),
    ]


def use_model(provider: str, model: str) -> None:
    """Switch what the next call runs on. One already running keeps its model."""
    global active
    choice = next((c for c in list_models() if c["provider"] == provider), None)
    if choice is None or model not in choice["models"]:
        raise ValueError(f"{model} isn't available on {provider}.")
    if not choice["ready"]:
        raise ValueError(f"{KEY_VARS[provider]} is not set. Add it to .env at the repo root.")
    active = ActiveModel(provider, model)


@cache
def _get_client(provider: str) -> Anthropic | OpenAI:
    """Build each client on first use so the server can boot without a key set."""
    if provider not in MODELS:
        raise RuntimeError(
            f"LLM_PROVIDER is {provider!r}, expected one of "
            f"{sorted([*MODELS, 'local'])}."
        )
    if not os.getenv(KEY_VARS[provider]):
        raise RuntimeError(
            f"LLM_PROVIDER is {provider!r} but {KEY_VARS[provider]} is not set. "
            "Add it to .env at the repo root."
        )
    # Each SDK reads its own key from the environment.
    return Anthropic() if provider == "anthropic" else OpenAI()


T = TypeVar("T", bound=BaseModel)


def _parse_local(prompt: str, output_format: type[T], model: str) -> T:
    """The local path: Ollama's own REST API instead of an SDK, no client and no key.

    `format` is `output_format`'s JSON schema, which Ollama uses to constrain
    decoding rather than just asking nicely for JSON, the same structured-output
    guarantee `messages.parse`/`responses.parse` give the other two providers.
    """
    try:
        response = requests.post(
            f"{OLLAMA_HOST}/api/chat",
            json={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "format": output_format.model_json_schema(),
                "stream": False,
                # Thinking only adds wait time to a fixed-shape task, and the
                # schema above already constrains the answer.
                "think": False,
                # Deterministic, same reasoning as every other provider here:
                # this is a structured drill, not a conversation.
                "options": {"temperature": 0},
            },
            timeout=120,
        )
    except requests.exceptions.RequestException as e:
        raise RuntimeError(
            f"Ollama not reachable at {OLLAMA_HOST}. Run `ollama serve` "
            "(or open the Ollama app)."
        ) from e

    # Ollama answered, so it's running: an error here is about the request, most
    # often a model that isn't pulled. Its own message says which, and telling
    # you to start a server that's already up would send you the wrong way.
    if not response.ok:
        try:
            body = response.json()
        except ValueError:
            body = None
        # Not response.text: a non-JSON body can be a whole HTML error page, and
        # this message is shown in the UI as is.
        detail = body.get("error") if isinstance(body, dict) else None
        detail = str(detail or "").strip().rstrip(".") or "no details"
        hint = (
            f" Run `ollama pull {model}`, or set OLLAMA_MODEL in .env to "
            "a model you have."
            if response.status_code == 404
            else ""
        )
        raise RuntimeError(
            f"Ollama returned {response.status_code}: {detail}.{hint}"
        )

    return output_format.model_validate_json(response.json()["message"]["content"])


def _parse(prompt: str, max_tokens: int, output_format: type[T]) -> T:
    """One structured-output call, forced into `output_format`.

    The prompts are identical whichever provider is running, only the parse
    mechanics differ, so the branch lives here and nowhere else.
    """
    provider, model = active
    if provider == "local":
        return _parse_local(prompt, output_format, model)

    client = _get_client(provider)
    if isinstance(client, Anthropic):
        parsed = client.messages.parse(
            model=model,
            max_tokens=max_tokens + THINKING_TOKENS,
            messages=[{"role": "user", "content": prompt}],
            output_format=output_format,
        ).parsed_output
    else:
        # High effort is what stops the smaller models writing the misspelling
        # into the practice sentence.
        parsed = client.responses.parse(
            model=model,
            max_output_tokens=max_tokens + THINKING_TOKENS,
            reasoning={"effort": "high"},
            input=prompt,
            text_format=output_format,
        ).output_parsed
    if parsed is None:
        raise RuntimeError(f"{model} returned no parsed output (likely a refusal).")
    return parsed


@contextmanager
def _logged_call(kind: str, asked: list[str]) -> Iterator[dict[str, Any]]:
    """Append one line to LLM_LOG for the model call made inside the block.

    The block fills in `raw` (everything the model returned) and `kept` (what
    got past validation), and the difference is what was dropped. A call that
    raises is logged with the error and still raises. A log that can't be
    written never fails the request.
    """
    call: dict[str, Any] = {"raw": [], "kept": []}
    provider, model = active  # read now, since a switch can land mid-call
    started = time.monotonic()
    try:
        yield call
    except Exception as e:
        call["error"] = f"{type(e).__name__}: {e}"
        raise
    finally:
        line = {
            "time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            "kind": kind,
            "provider": provider,
            "model": model,
            "seconds": round(time.monotonic() - started, 1),
            "asked": asked,
            "raw": [item.model_dump() for item in call["raw"]],
            "kept": [item.model_dump() for item in call["kept"]],
            "error": call.get("error"),
        }
        try:
            with LLM_LOG.open("a", encoding="utf-8") as log:
                log.write(json.dumps(line, ensure_ascii=False) + "\n")
        except OSError:
            logger.exception("could not write %s", LLM_LOG)


# structured output shapes (the model is forced to return exactly these)

class Drill(BaseModel):
    sentence: str
    target_words: list[str]


class GeneratedDrills(BaseModel):
    drills: list[Drill]


_EDGE_MARKS = re.compile(r"^\W+|\W+$")

NO_USABLE_SENTENCES = "The model returned no usable sentences. Try again."


def strip_marks(raw: str) -> str:
    """Drop anything that isn't a letter or digit from both ends, and keep the
    case. Marks inside stay: "can't" and "well-known" are one word each.
    Punctuation is graded by its own tab, so none of it can fail a word."""
    return _EDGE_MARKS.sub("", raw)


def normalize(raw: str) -> str:
    """strip_marks, lowercased: which word this is, however it was written, so
    "Separate," and "'separate" both read as "separate".

    Defined once for both ends, the check that a target is in its sentence and
    the grader that looks for it in what you typed: a target one accepts has to
    be one the other can find, or the drill grades nothing.
    """
    return strip_marks(raw).lower()


def _usable_drills(drills: list[Drill], asked: list[str], count: int) -> list[Drill]:
    """Keep the drills the app can actually use, and say why the rest went.

    Nothing the model returns is trusted. A target word missing from its sentence
    means the drill grades nothing, and it usually means the model wrote the word
    wrong or in another form, which is worse: the sentence would teach it.
    The targets kept are the `asked` words in the sentence, not the model's own
    list, since every target graded joins the weak list.
    Whether a drill was good enough to keep isn't something to retry for, so
    this only filters. Stray whitespace is cleaned up rather than dropped: the
    typing box can't hold a line break, so a sentence with one can't be finished.
    """
    kept: list[Drill] = []
    seen: set[str] = set()
    for drill in drills:
        sentence = " ".join(drill.sentence.split())
        in_sentence = {normalize(token) for token in sentence.split()}
        targets = [word for word in asked if normalize(word) in in_sentence]
        if not sentence.isascii():
            reason = "it has a character a keyboard can't type"
        elif not all(normalize(word) in in_sentence for word in drill.target_words):
            reason = "a target word is not in the sentence"
        elif not targets:
            reason = "it has none of the words asked for"
        elif sentence.lower() in seen:
            reason = "it repeats an earlier sentence"
        else:
            seen.add(sentence.lower())
            kept.append(Drill(sentence=sentence, target_words=targets))
            continue
        logger.warning("dropped a practice sentence, %s: %r", reason, drill.sentence)
    return kept[:count]


# Shared by every practice prompt, so both kinds of session obey the same rules
ASCII_RULE = (
    "Use straight ASCII characters only: no curly quotes or apostrophes, "
    "no dashes except a hyphen, no accented letters. "
)


def _practice_call(kind: str, words: list[str], prompt: str, count: int) -> GeneratedDrills:
    """One model call for practice sentences: parse, keep the usable ones, log it."""
    with _logged_call(kind, words) as call:
        generated = _parse(prompt, 1000, GeneratedDrills)
        drills = _usable_drills(generated.drills, words, count)
        call.update(raw=generated.drills, kept=drills)
        if not drills:
            raise RuntimeError(NO_USABLE_SENTENCES)
    return GeneratedDrills(drills=drills)


def generate_drills(words: list[str], count: int = 9) -> GeneratedDrills:
    joined = ", ".join(words)
    prompt = (
        f"Write {count} English typing-practice items of mixed length and form: "
        "some short phrases (4-7 words), some medium sentences (8-13), and some longer "
        "ones (13-18). Vary them so the set feels random. "
        f"Weave in these words the user commonly misspells, spread across the set so "
        f"each word appears at least once: {joined}. "
        "Keep them everyday and easy to read. "
        + ASCII_RULE
        + "For each item, list which of the target words it contains."
    )
    return _practice_call("practice", words, prompt, count)


def generate_word_drills(word: str, count: int = 10) -> GeneratedDrills:
    """One word practice: a single weak word in every sentence.

    Its own prompt because the goal is different: the same word typed right
    many times over, not a varied set.
    """
    prompt = (
        f"The user is drilling one word they keep misspelling: {word}. The goal is "
        "to type it correctly many times in a row, in different surroundings, until "
        f"the spelling is automatic. Write {count} English sentences of 6 to 14 "
        f"words. Every sentence must contain {word} exactly as written: not another "
        "form of it, not a plural, not a different tense. Put it in a different "
        "place each time (near the start, in the middle, at the end) and in a "
        "different everyday situation, so no two sentences feel alike. Keep the "
        "words around it plain and common, so the drilled word is the hardest one "
        "in each sentence. "
        + ASCII_RULE
        + "For each sentence, list the target word."
    )
    return _practice_call("word practice", [word], prompt, count)


# punctuation practice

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

# One feature per sentence, on purpose: you're learning where a semicolon goes,
# not juggling four rules at once. The capital that opens a sentence and the
# mark that closes it are the baseline every sentence has, so neither counts as
# a feature. Question and exclamation marks are the exception, since there the
# closing mark is the thing being practiced.
#
# Each feature is filed under the mark the grader reports it as (MARK_NAMES),
# which is how a mark you keep missing finds its sentences.
PUNCTUATION_FEATURES: list[tuple[str, str]] = [
    ("comma", "a comma separating items in a list"),
    ("comma", "a comma after an introductory clause"),
    ("semicolon", "a semicolon joining two independent clauses"),
    ("colon", "a colon introducing an explanation"),
    # Spelled out with ( ) because without them the local model writes commas instead
    ("parenthesis", "parentheses ( ) around an optional detail right after a noun, such as a place, a time, or a nickname"),
    ("hyphen", "a hyphenated compound word"),
    ("apostrophe", "an apostrophe in a contraction"),
    ("apostrophe", "an apostrophe showing possession"),
    ("quotation mark", "quoted speech with the comma inside the closing quotation mark"),
    ("question mark", "a question mark"),
    ("exclamation mark", "an exclamation mark"),
    ("capital", "a capitalized proper noun in the middle of the sentence"),
]
_FEATURE_MARKS = {feature: mark for mark, feature in PUNCTUATION_FEATURES}


class PunctuationDrill(BaseModel):
    sentence: str
    feature: str


class GeneratedPunctuationDrills(BaseModel):
    drills: list[PunctuationDrill]


# Closes on a mark, with room for the quotation mark after it: She said, "Go."
_ENDS_WITH_MARK = re.compile(r'[.?!]"?$')

# Rules from the prompt that a sentence can still break. Each one is only a
# request to the model, and a sentence that breaks one is graded as a mistake
# the user made.
_RULE_BREAKS = [
    (re.compile(r"\s[,;:.?!]"), "it has a space before a mark"),
    (re.compile(r"\s\s"), "it has a double space"),
    (re.compile(r"\s-|-\s"), "it has a dash that is not inside a word"),
    (re.compile(r"\w\(|\(\s|\s\)"), "it has a parenthesis spaced wrong"),
]


def _punctuation_problem(sentence: str, feature: str) -> str | None:
    """Why a punctuation sentence breaks the prompt's rules, or None if it doesn't."""
    if not sentence:
        return "it is empty"
    if not sentence.isascii():
        return "it has a character a keyboard can't type"
    if not _ENDS_WITH_MARK.search(sentence):
        return "it doesn't end with a period, question mark, or exclamation mark"
    for pattern, problem in _RULE_BREAKS:
        if pattern.search(sentence):
            return problem
    marks = {MARK_NAMES.get(char) for char in sentence}
    if any(char.isupper() for char in sentence[1:]):  # past the opening capital
        marks.add("capital")
    mark = _FEATURE_MARKS.get(feature)
    if mark and mark not in marks:
        return f"it has no {mark} to practice"
    return None


def _usable_punctuation_drills(
    drills: list[PunctuationDrill], count: int
) -> list[PunctuationDrill]:
    """Keep the sentences that follow the prompt's rules, and log why the rest went.

    Stray whitespace around a sentence is trimmed rather than dropped: the
    grader trims what you type, so a trailing space in the sentence itself would
    count against you for nothing.
    """
    kept: list[PunctuationDrill] = []
    seen: set[str] = set()
    for drill in drills:
        sentence = drill.sentence.strip()
        problem = _punctuation_problem(sentence, drill.feature)
        if problem is None and sentence in seen:
            problem = "it repeats an earlier sentence"
        if problem:
            logger.warning(
                "dropped a punctuation sentence, %s: %r", problem, drill.sentence
            )
            continue
        seen.add(sentence)
        kept.append(drill.model_copy(update={"sentence": sentence}))
    return kept[:count]


def generate_punctuation_drills(
    weak_marks: list[str], count: int = 9
) -> GeneratedPunctuationDrills:
    """Punctuation session: one sentence per feature, nothing else in it.

    `weak_marks` are the marks you miss most, worst first. Their features go
    into the session first so it can't drop them, and the rest of the catalog
    fills the remaining slots at random so it isn't the same nine every time.
    Nothing repeats. The prompt names the weak marks too, so those sentences
    give you more of the mark to get wrong.
    """
    weak = [f for mark in weak_marks for m, f in PUNCTUATION_FEATURES if m == mark]
    rest = [f for _, f in PUNCTUATION_FEATURES if f not in weak]
    random.shuffle(rest)
    features = (weak + rest)[:count]
    listed = "\n".join(f"{i}. {feature}" for i, feature in enumerate(features, start=1))
    focus = (
        f"The user most often gets these wrong: {', '.join(weak_marks)}. Where "
        "the feature allows it, give those sentences more than one instance of "
        "it, such as a longer list or two possessives. "
        if weak_marks
        else ""
    )
    prompt = (
        f"Write {len(features)} English typing-practice sentences of mixed length "
        "(5 to 16 words), one for each item below, in order. Each sentence must "
        "use exactly the one feature it is written for and no other punctuation "
        "beyond the capital letter that opens it and the mark that closes it. "
        + focus
        + "Rules: straight ASCII quotation marks and apostrophes only; one space "
        "after every mark and never a space before one, except an opening "
        "parenthesis, which has a space before it and none after; no dashes of any "
        "kind except the hyphen inside a compound word; every sentence ends with a "
        "period, question mark, or exclamation mark. Keep them everyday and easy "
        "to read. Return each sentence with its feature written exactly as "
        "listed.\n\n" + listed
    )
    with _logged_call("punctuation", features) as call:
        generated = _parse(prompt, 1000, GeneratedPunctuationDrills)
        drills = generated.drills
        # The local model rewords the labels but keeps the order, so with none
        # missing, a sentence's position says which feature it was written for.
        if len(drills) == len(features):
            drills = [
                drill.model_copy(update={"feature": feature})
                for drill, feature in zip(drills, features)
            ]
        drills = _usable_punctuation_drills(drills, len(features))
        call.update(raw=generated.drills, kept=drills)
        if not drills:
            raise RuntimeError(NO_USABLE_SENTENCES)
    return GeneratedPunctuationDrills(drills=drills)
