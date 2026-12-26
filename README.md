# Typing Practice

![A practice session: typing a sentence, with wrong letters shown in red](docs/practice.gif)

<p>
  <img src="docs/free-type.png" alt="Free Type: a board of common words with your wpm and accuracy above it" width="49%">
  <img src="docs/stats.png" alt="Stats: wpm and accuracy by day, and the words you struggle with" width="49%">
</p>

It keeps a list of words you misspell, has an LLM write practice sentences around them, and grades what you type. Words you keep missing stay in rotation, and words you get right ten times in a row graduate out.

## How it works

**Practice**: Your seven weakest words, plus a graduated word when it's due for a re-test (after 1, 3, 7, then 21 days), rotate into 9 sentences. A session takes 10-30 seconds to generate. If the model can't write them (Ollama down, missing key), you type the words on their own instead, with a note saying why. **One word practice** picks one of your weak words at random and puts it in all 10 sentences, each in a different context. It only tracks that word's streak and the session itself: no wpm or accuracy, and other words you miss aren't counted.

**Free Type**: A board of common English words, minus the ones you're already drilling. Space ends a word. Miss the same word three times and it joins your weak list.

**Punctuation**: Nine sentences per session, each drilling one of 11 punctuation features (commas, semicolons, colons, apostrophes, quotes, and so on). The marks you miss most come first. Spelling doesn't count here.

Case counts everywhere: a capital typed lowercase, or the other way around, is a miss in every mode.

**Stats**: Your speed and accuracy by day, the words and punctuation you miss, and the typos you repeat: any exact wrong spelling of a word you've made twice or more, in any kind of session.

## Running it

Needs [uv](https://docs.astral.sh/uv/), Node 22 and pnpm.

```
make install
```

Then in two terminals:

```
make backend
make frontend
```

Open the URL from `make frontend` and pick a profile (see Profiles). Runs on a local Ollama model by default, so no API key is needed (see Setup).

To run on a single port with no Vite dev server, build the frontend and let the backend serve it:

```
make serve
```

Open http://localhost:8016. The backend serves `frontend/dist` if it exists, and forwards `/api/...` to its routes the way the dev proxy does.

The backend port is set in the `Makefile`, the frontend port in `frontend/vite.config.ts`.

This is still a local setup with no login, so don't expose the port to a network.

## Profiles

| | Personal | Testing |
|---|---|---|
| database | `typing.db` | `typing_test.db` |
| transcripts | `sessions/` | `sessions_test/` |
| sentences | LLM-generated from your weak words | canned set from `test_agent.py` |

Separate files, not a flag. Test data cannot reach your real numbers. The backend binds each request to a profile via an `X-Profile` header; nothing is remembered client-side.

The testing profile lets you click through the UI without paying for model calls or waiting 10+ seconds per session.

## Setup

By default the app runs free and local: have [Ollama](https://ollama.com) running with a text model pulled (`OLLAMA_MODEL`, defaults to `qwen3.5:4b`). No key and no internet needed, but only as good as the model you've got pulled.

To use a paid model instead, copy `.env.example` to `.env` at the repo root (a fresh clone has no `.env`) and set:

```
ANTHROPIC_API_KEY=your-key-here
OPENAI_API_KEY=your-key-here
LLM_PROVIDER=anthropic  # or openai, local is the default
```

Only set the key for the provider you're using. If it's missing, the server prints which variable it needs rather than crashing.

You can also switch models from the **Models** tab: every Ollama text model you've pulled (minus any with "abliterated", "coder", "instruct" or "ocr" in the name), plus three each from Anthropic and OpenAI, greyed out until their key is set. The pick isn't saved, so restarting the backend goes back to `LLM_PROVIDER`.

## Test

The same checks CI runs:

```
uv run ruff check backend tests
uv run pytest
cd frontend && pnpm test && pnpm build
```

The tests don't need Ollama or an API key.
