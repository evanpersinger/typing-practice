import {
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type KeyboardEvent,
  type RefObject,
} from "react";
import {
  fetchDrills,
  fetchTextDrills,
  submitResults,
  type Drill,
} from "../api";
import { reachedEnd } from "../grade";
import {
  FREE_CARET,
  FREE_MISS,
  FREE_PENDING,
  SESSION_INTRO,
  START_BUTTON,
  WORD_SURFACE,
} from "../ui";

export type Phase = "idle" | "loading" | "typing" | "submitting";

// The practice sentence's box. Same surface as the Free Type board, deliberately:
// one app, one ground under the words. The padding is its own, because the
// sentence is set well above a board word's size and the board's px-10 reads as
// a tight margin around type that big.
const PROMPT_BOARD = `${WORD_SURFACE} px-14 py-12`;

// The most a single gap between keystrokes adds to a sentence's time. Long
// enough that stopping to think about a hard word still counts, short enough
// that stepping away mid-sentence doesn't drag your wpm down.
const MAX_PAUSE_MS = 5000;

// The backend's own limit on pasted text. Far past the 100 sentences a session
// holds, so a paste cut off here still gets told it has too many.
const MAX_PASTE_LENGTH = 100_000;

// The caret in front of the next letter, drawn as a background on that letter
// instead of a box of its own. A box between two letters is a place the line can
// break, so a word at the right edge split in two at the caret and the break
// moved with every keystroke. A background takes no room, so typing can't change
// where the lines wrap.
const PROMPT_CARET =
  "bg-[linear-gradient(white,white)] bg-no-repeat bg-[length:2px_1.05em] bg-left";

// The sentence you're copying, drawn character by character against what you've
// typed so far. Same three states and the same caret as the Free Type board, so a
// grey letter means the same thing in both modes: one you haven't reached yet.
function PromptText({
  sentence,
  typed,
  strict = false,
}: {
  sentence: string;
  typed: string;
  strict?: boolean;
}) {
  const letters = [...sentence];
  // What you typed past the end of the sentence, rendered rather than dropped:
  // you should see what you actually typed. Inline rather than out of flow like
  // the board's, since there's nothing after the sentence for it to shove along.
  const overflow = typed.slice(letters.length);
  // Case-insensitive by default, the same as the backend's grader and the board: a
  // capital you typed lowercase still grades correct, so it can't render red. `strict`
  // is the punctuation tab's, where that capital is exactly the miss.
  const matches = (char: string, i: number) =>
    strict ? typed[i] === char : typed[i].toLowerCase() === char.toLowerCase();
  const letterClass = (char: string, i: number) =>
    i >= typed.length ? FREE_PENDING : matches(char, i) ? "" : FREE_MISS;

  return (
    <>
      {letters.map((char, i) => (
        <span
          key={i}
          className={`${letterClass(char, i)} ${i === typed.length ? PROMPT_CARET : ""}`}
        >
          {char}
        </span>
      ))}
      {/* After the overflow, not before it: the caret sits at the end of what
          you've typed, and past the last letter that's past the overflow too. */}
      {overflow && <span className={FREE_MISS}>{overflow}</span>}
      {typed.length >= letters.length && <span className={FREE_CARET} />}
    </>
  );
}

/**
 * The board and the invisible input behind it: everything between the sentence
 * on screen and your keystrokes. Practice's first, and the punctuation tab's
 * too, because the input's attributes (no paste, no autocorrect) are exactly
 * the kind of thing that drifts when copied. Mount it with a key per sentence
 * so the input starts fresh each time.
 *
 * On the board rather than loose on the wall photo, and the only copy of the
 * sentence on screen: you type into this line, so a second copy of your own
 * text under it is just noise. Clicking anywhere on the board puts the cursor
 * back, since the input catching your keystrokes is off screen.
 */
export function SentenceBoard({
  sentence,
  typed,
  strict,
  inputRef,
  onChange,
  onKeyDown,
}: {
  sentence: string;
  typed: string;
  strict?: boolean;
  inputRef: RefObject<HTMLInputElement>;
  onChange: (e: ChangeEvent<HTMLInputElement>) => void;
  onKeyDown?: (e: KeyboardEvent<HTMLInputElement>) => void;
}) {
  return (
    <div className={PROMPT_BOARD} onClick={() => inputRef.current?.focus()}>
      <p className="font-mono text-[2.6rem] leading-[1.6]">
        <PromptText sentence={sentence} typed={typed} strict={strict} />
      </p>
      {/* Invisible on purpose, the same as the Free Type board's: what you
          type is drawn into the sentence above. Fixed to the corner of the
          viewport, so unlike the board's there's no scroll for focusing it
          to throw: one sentence, no page under it to move. */}
      <input
        ref={inputRef}
        className="fixed top-0 left-0 size-px opacity-0"
        value={typed}
        onChange={onChange}
        onKeyDown={onKeyDown}
        // Pasting the sentence in is not typing it. It also lands a drill of
        // a few milliseconds in the database, which clears the duration
        // filter the wpm average is built on and drags that average for good.
        onPaste={(e) => e.preventDefault()}
        autoComplete="off"
        autoCorrect="off"
        spellCheck={false}
      />
    </div>
  );
}

/**
 * Everything a practice session remembers, and everything it does.
 *
 * Called from App unconditionally rather than from the component below, so
 * leaving the tab mid-sentence doesn't throw the session away: the JSX is what's
 * conditional, not the state. `active` is that condition.
 *
 * `stopClock` is on the returned object because it isn't only practice's to
 * call: every other tab stops this clock on the way in, so reading your stats
 * never counts as typing time.
 */
export function usePractice(
  active: boolean,
  setError: (message: string | null) => void,
) {
  const [phase, setPhase] = useState<Phase>("idle");
  const [drills, setDrills] = useState<Drill[]>([]);
  const [index, setIndex] = useState(0);
  const [typed, setTyped] = useState<string[]>([]);
  const [durations, setDurations] = useState<number[]>([]);
  const [current, setCurrent] = useState("");
  // Your own text, from the start screen's box. Not part of reset(), so text
  // that was refused, or a session you left, doesn't have to be pasted again.
  const [ownText, setOwnText] = useState("");

  // Clock for the sentence on screen. Nothing displays it any more, but it's
  // still what wpm is computed from, so it has to stay honest: it counts only
  // time you spent actually typing, starting on your first keystroke rather
  // than on display, and stopping when you leave the tab. A gap between
  // keystrokes adds at most MAX_PAUSE_MS. `banked` holds the time so far on this
  // sentence, so leaving the tab and coming back resumes instead of restarting.
  const lastKeyAt = useRef<number | null>(null);
  const banked = useRef(0);

  function bankSinceLastKey(now: number) {
    if (lastKeyAt.current === null) return;
    banked.current += Math.min(now - lastKeyAt.current, MAX_PAUSE_MS);
  }

  function stopClock() {
    bankSinceLastKey(Date.now());
    lastKeyAt.current = null;
  }

  function resetClock() {
    lastKeyAt.current = null;
    banked.current = 0;
  }

  // Put the cursor back in the box on a new sentence and on returning from the
  // Stats tab, otherwise you come back mid-sentence and type into nothing.
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (active && phase === "typing") inputRef.current?.focus();
  }, [active, phase, index]);

  /** Wipe every trace of the last session. Whoever clears state, clears all of
   *  it: a stale duration or a running clock leaking into the next session is
   *  the kind of bug you only notice in the numbers weeks later. */
  function reset() {
    setDrills([]);
    setTyped([]);
    setDurations([]);
    setIndex(0);
    setCurrent("");
    resetClock();
  }

  /** With `text`, the session is that text. Without, it's generated sentences. */
  async function start(text?: string) {
    setError(null);
    setPhase("loading");
    try {
      const loaded = text
        ? await fetchTextDrills(text)
        : (await fetchDrills()).drills;
      if (loaded.length === 0) {
        setError("No words to practice yet. Add some in the Words tab.");
        setPhase("idle");
        return;
      }
      reset();
      setDrills(loaded);
      setPhase("typing");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not reach the backend.");
      setPhase("idle");
    }
  }

  /**
   * Submit the finished sentences.
   *
   * `count` is how many sentences you actually pressed Enter on. It's the whole
   * set on a normal run, and fewer when you end early. Only completed sentences
   * are graded: a half-typed one isn't a misspelling, it's an interruption, and
   * counting it would put a word back in rotation you never got to finish.
   */
  async function finish(
    allTyped: string[],
    allDurations: number[],
    count: number,
  ) {
    const perDrill = drills.slice(0, count).map((drill, i) => {
      const typedText = allTyped[i] ?? "";
      return {
        sentence: drill.sentence,
        typed: typedText,
        duration_ms: allDurations[i] ?? 0,
        target_words: drill.target_words,
      };
    });
    setPhase("submitting");
    try {
      await submitResults(perDrill);
      // A retry that got through clears the failure it was retrying, or the
      // start screen goes on saying the submit failed.
      setError(null);
      // Straight back to the start screen, the way Free Type ends. The recap
      // this used to show is the same SessionRecap the stats tab renders from
      // the session just saved, and one screen is enough places for it to live.
      reset();
      setPhase("idle");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not submit results.");
      setPhase("typing");
    }
  }

  /** Quit mid-session and keep the sentences you finished.
   *
   *  A sentence counts once you've pressed Enter on it, so `index` is exactly
   *  how many are real. The one on screen and everything after it is dropped.
   *  Quitting on the very first sentence means there's nothing to submit, so we
   *  skip the round trip and the model call entirely. */
  function end() {
    stopClock();
    if (index === 0) {
      reset();
      setPhase("idle");
      return;
    }
    void finish(typed, durations, index);
  }

  /** Leaving the tab mid-sentence throws the whole attempt away, no submit at
   *  all: unlike `end`, a deliberate quit that keeps what you finished, this
   *  is what happens when you wander off to another tab without meaning to
   *  end anything. Only a session you actually finish gets tracked. */
  function abandon() {
    stopClock();
    reset();
    setPhase("idle");
  }

  /** `finalText` is passed in rather than read from `current`: this runs inside
   *  the keystroke that finished the sentence, before that keystroke has reached
   *  state. */
  function nextSentence(finalText: string) {
    const updatedTyped = [...typed];
    updatedTyped[index] = finalText;
    setTyped(updatedTyped);

    stopClock();
    const updatedDurations = [...durations];
    updatedDurations[index] = banked.current;
    setDurations(updatedDurations);
    resetClock();

    setCurrent("");
    if (index + 1 >= drills.length) {
      void finish(updatedTyped, updatedDurations, drills.length);
    } else {
      setIndex(index + 1);
    }
  }

  function handleChange(e: ChangeEvent<HTMLInputElement>) {
    const now = Date.now();
    bankSinceLastKey(now);
    lastKeyAt.current = now;

    // The next sentence appears the moment you type the last character of this
    // one. Reaching the end, not typing it right: a sentence typed wrong is
    // still a sentence you typed, and grading it is the whole point.
    const value = e.target.value;
    if (reachedEnd(value, drills[index].sentence)) {
      nextSentence(value);
    } else {
      setCurrent(value);
    }
  }

  return {
    phase,
    drills,
    index,
    current,
    inputRef,
    ownText,
    setOwnText,
    start,
    end,
    abandon,
    reset,
    stopClock,
    handleChange,
  };
}

type PracticeState = ReturnType<typeof usePractice>;

/** The practice screen. Holds nothing itself: everything it draws comes off the
 *  hook above, which App keeps alive across tab switches. */
export function Practice({
  state,
  error,
}: {
  state: PracticeState;
  error: string | null;
}) {
  const { phase, drills, index, current, inputRef, start, handleChange } = state;
  const { ownText, setOwnText } = state;

  return (
    <>
      {phase === "idle" && (
        <>
          <button className={START_BUTTON} onClick={() => start()}>
            Start session
          </button>
          <p className={SESSION_INTRO}>
            These sentences include the words you need to practice. Type one
            sentence at a time. Your results are saved when the session ends,
            and the stats tab has them.
          </p>
          {error && <p className="mt-4 text-[#ff7a70]">{error}</p>}
          <form
            className="mt-10 flex max-w-[640px] flex-col items-start gap-2.5"
            onSubmit={(e) => {
              e.preventDefault();
              void start(ownText);
            }}
          >
            <label htmlFor="own-text" className="text-[1.6rem]">
              Or practice your own text
            </label>
            <textarea
              id="own-text"
              className="w-full resize-y rounded-md border border-[#4a4f4c] bg-[#1e2220] px-5 py-3 font-mono text-[1.4rem] text-white outline-none placeholder:text-[#7d827e] focus:border-white"
              rows={4}
              maxLength={MAX_PASTE_LENGTH}
              value={ownText}
              onChange={(e) => setOwnText(e.target.value)}
              placeholder="paste a paragraph"
              spellCheck={false}
            />
            <button
              type="submit"
              disabled={!ownText.trim()}
              className="cursor-pointer rounded-md border border-white px-6 py-3 text-[1.6rem] text-white no-underline hover:bg-white/8 disabled:cursor-default disabled:opacity-40"
            >
              Type this
            </button>
          </form>
        </>
      )}

      {/* The model is writing your sentences, which takes a while. The
          spinner is the only thing on screen that says so. */}
      {phase === "loading" && (
        <>
          <p className="mt-0 mb-7 text-[2.4rem]">Starting session…</p>
          {/* One white arc on an invisible ring, rather than a white
              circle over a gray one. Same reason everything else here is
              pure white: no gray anywhere. */}
          <div className="size-11 animate-[spin_0.8s_linear_infinite] rounded-full border-[3px] border-transparent border-t-white" />
        </>
      )}

      {phase === "typing" && drills[index] && (
        <>
          <SentenceBoard
            key={index}
            sentence={drills[index].sentence}
            typed={current}
            inputRef={inputRef}
            onChange={handleChange}
          />
          {error && <p className="mt-4 text-[#ff7a70]">{error}</p>}
        </>
      )}

      {phase === "submitting" && <p>Checking your typing…</p>}
    </>
  );
}
