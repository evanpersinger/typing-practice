import { useState } from "react";
import { fetchMastery, type MasteryResponse } from "../api";
import { HEADING, WORD_SURFACE } from "../ui";

// What each mark is for, keyed by the backend's mark names. A mark missing
// here still gets its bar, under its backend name and with no description.
const MARKS: Partial<Record<string, { title: string; about: string }>> = {
  period: { title: "Periods", about: "End a statement." },
  comma: {
    title: "Commas",
    about: "Separate items in a list, and set off an opening clause.",
  },
  apostrophe: {
    title: "Apostrophes",
    about: "Make a contraction (it's, don't) or show possession (Sam's).",
  },
  "question mark": { title: "Question marks", about: "End a question." },
  "exclamation mark": {
    title: "Exclamation marks",
    about: "End a sentence said with force.",
  },
  "quotation mark": {
    title: "Quotation marks",
    about: "Wrap quoted speech, with the comma inside the closing mark.",
  },
  hyphen: { title: "Hyphens", about: "Join a compound word, like well-known." },
  colon: { title: "Colons", about: "Introduce an explanation or a list." },
  semicolon: {
    title: "Semicolons",
    about: "Join two complete sentences that belong together.",
  },
  capital: {
    title: "Capital letters",
    about: "Start a sentence and a name, like a person or a place.",
  },
};

// The three sections, one on screen at a time, in button order.
const VIEWS = [
  { id: "punctuation", label: "Punctuation" },
  { id: "words", label: "Word length" },
  { id: "sentences", label: "Sentence length" },
] as const;
type View = (typeof VIEWS)[number]["id"];

// The tab bar's boxes, a size down, since these sit under it.
const VIEW_BUTTON =
  "cursor-pointer rounded-lg border border-[#c2a878] px-4 py-1.5 " +
  "text-[1.2rem] whitespace-nowrap text-[#c2a878] no-underline";
const VIEW_ON = `${VIEW_BUTTON} bg-[#c2a878]/15`;
const VIEW_OFF = `${VIEW_BUTTON} hover:bg-[#c2a878]/8`;

/** A filled bar, `steps` of `total`. The fill is a width percentage set inline,
 *  since Tailwind can only generate classes it can see in the source. `tall` is
 *  the one on the wall; the rest sit in a box of the grey its track uses, so
 *  theirs is darker. */
function Bar({
  steps,
  total,
  label,
  tall = false,
}: {
  steps: number;
  total: number;
  label: string;
  tall?: boolean;
}) {
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={total}
      aria-valuenow={steps}
      className={`${tall ? "h-5 bg-[#4a4f4c]" : "h-3 bg-[#2a2e2c]"} w-full overflow-hidden rounded-full`}
    >
      <div
        className="h-full rounded-full bg-[#7fb069]"
        style={{ width: `${total ? (100 * steps) / total : 0}%` }}
      />
    </div>
  );
}

/** Everything the Progress tab remembers. Fetched fresh every time you open
 *  the tab, so it always includes the session you just finished. */
export function useProgress(setError: (message: string | null) => void) {
  const [data, setData] = useState<MasteryResponse | null>(null);
  const [view, setView] = useState<View>("punctuation");

  async function open() {
    try {
      setData(await fetchMastery());
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load your progress.");
    }
  }

  function reset() {
    setData(null);
    setView("punctuation");
  }

  return { data, view, setView, open, reset };
}

type ProgressState = ReturnType<typeof useProgress>;

// Bigger than the per-level headings, same as Stats' Total: each labels
// everything under it.
const TITLE = "mt-0 mb-2.5 text-[2.6rem] font-semibold";
// Capped where the tab isn't: a line of text the width of the window is hard to read.
const BLURB = "mt-0 mb-4 max-w-[880px] text-[1.1rem]";

// As many boxes as fit at 15rem or wider, stretched to fill the row.
const GRID =
  "grid grid-cols-[repeat(auto-fill,minmax(min(15rem,100%),1fr))] gap-5";

/** One level in a box as tall as its text: its name and how far along it is,
 *  what it is if that needs saying, and its bar, at the bottom so the bars in a
 *  row line up. */
function Level({
  title,
  about,
  steps,
  total,
}: {
  title: string;
  about?: string;
  steps: number;
  total: number;
}) {
  return (
    <section className={`${WORD_SURFACE} flex flex-col p-5`}>
      <div className="flex items-baseline justify-between gap-3">
        <h3 className={HEADING}>{title}</h3>
        <span className="text-[1.1rem] whitespace-nowrap">
          {steps >= total ? "mastered" : `${steps} / ${total}`}
        </span>
      </div>
      {about && <p className="mt-0 mb-3 text-[1.1rem]">{about}</p>}
      <div className="mt-auto">
        <Bar steps={steps} total={total} label={title} />
      </div>
    </section>
  );
}

/** Where you're at, one section at a time: punctuation (one bar for all of it
 *  and a level per mark), a level per word length, or one per sentence length. */
export function Progress({
  state,
  error,
}: {
  state: ProgressState;
  error: string | null;
}) {
  const { data, view, setView } = state;
  const marks = data?.punctuation ?? [];
  const total = data ? data.steps * marks.length : 0;
  const filled = marks.reduce((sum, mark) => sum + mark.steps, 0);
  const overall = total ? Math.round((100 * filled) / total) : 0;

  return (
    <>
      {data === null && !error && <p>Loading your progress…</p>}

      {data && (
        <div className="flex flex-col gap-8">
          <div className="flex flex-wrap gap-3">
            {VIEWS.map(({ id, label }) => (
              <button
                key={id}
                className={view === id ? VIEW_ON : VIEW_OFF}
                aria-pressed={view === id}
                onClick={() => setView(id)}
              >
                {label}
              </button>
            ))}
          </div>

          {view === "punctuation" && (
            <>
              <section>
                <h2 className={TITLE}>Punctuation</h2>
                <p className={BLURB}>
                  {overall}% of the way to mastering every mark. Every mark you
                  type right in Practice, Punctuation or Free Type moves its bar
                  up a step, and every miss moves it back one. A full bar is
                  mastered.
                </p>
                <Bar steps={filled} total={total} label="All punctuation" tall />
              </section>

              <div className={GRID}>
                {marks.map((mark) => {
                  const info = MARKS[mark.mark];
                  return (
                    <Level
                      key={mark.mark}
                      title={info?.title ?? mark.mark}
                      about={info?.about}
                      steps={mark.steps}
                      total={data.steps}
                    />
                  );
                })}
              </div>
            </>
          )}

          {view === "words" && (
            <>
              <section>
                <h2 className={TITLE}>Word length</h2>
                <p className={BLURB}>
                  How well you type as words get longer, from every word you type
                  in Practice, Punctuation and Free Type. Each word typed right
                  moves its length's bar up a step, and each one you get wrong or
                  skip moves it back one. Separate from your weak words list.
                </p>
              </section>

              <div className={GRID}>
                {data.words.map((level, i) => (
                  <Level
                    key={level.letters}
                    title={
                      i === data.words.length - 1
                        ? `${level.letters}+ letter words`
                        : `${level.letters}-letter words`
                    }
                    steps={level.steps}
                    total={data.word_steps}
                  />
                ))}
              </div>
            </>
          )}

          {view === "sentences" && (
            <>
              <section>
                <h2 className={TITLE}>Sentence length</h2>
                <p className={BLURB}>
                  How well you hold up as sentences get longer, from every
                  Practice and Punctuation sentence. A sentence with every word
                  right moves its length's bar up a step. Each word you get wrong
                  or skip moves it back one, up to three a sentence. Punctuation
                  doesn't count here.
                </p>
                {data.phrases.length === 0 && (
                  <p className={BLURB}>
                    Finish a Practice or Punctuation session to see this.
                  </p>
                )}
              </section>

              <div className={GRID}>
                {data.phrases.map((level) => (
                  <Level
                    key={level.words}
                    title={`${level.words}-word sentences`}
                    steps={level.steps}
                    total={data.phrase_steps}
                  />
                ))}
              </div>
            </>
          )}
        </div>
      )}

      {error && <p className="mt-4 text-[#ff7a70]">{error}</p>}
    </>
  );
}
