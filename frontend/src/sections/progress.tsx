import { useState } from "react";
import { fetchMastery, type MasteryResponse } from "../api";
import { HEADING } from "../ui";

// What each mark is for, keyed by the backend's mark names. A mark missing
// here still gets its bar, under its backend name and with no description.
const MARKS: Record<string, { title: string; about: string }> = {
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

/** A filled bar, `steps` of `total`. The fill is a width percentage set inline,
 *  since Tailwind can only generate classes it can see in the source. */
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
      className={`${tall ? "h-5" : "h-3"} w-full overflow-hidden rounded-full bg-[#4a4f4c]`}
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

  async function open() {
    try {
      setData(await fetchMastery());
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load your progress.");
    }
  }

  function reset() {
    setData(null);
  }

  return { data, open, reset };
}

type ProgressState = ReturnType<typeof useProgress>;

/** Where you're at: one bar for all of punctuation, then a section per mark. */
export function Progress({
  state,
  error,
}: {
  state: ProgressState;
  error: string | null;
}) {
  const { data } = state;
  const marks = data?.punctuation ?? [];
  const total = data ? data.steps * marks.length : 0;
  const filled = marks.reduce((sum, mark) => sum + mark.steps, 0);
  const overall = total ? Math.round((100 * filled) / total) : 0;

  return (
    <>
      {data === null && !error && <p>Loading your progress…</p>}

      {data && (
        <div className="flex flex-col gap-8">
          <section>
            {/* Bigger than the per-mark headings, same as Stats' Total: it
                labels everything under it. */}
            <h2 className="mt-0 mb-2.5 text-[2.6rem] font-semibold">Punctuation</h2>
            <p className="mt-0 mb-4 text-[1.1rem]">
              {overall}% of the way to mastering every mark. Every mark you type
              right in Practice, Punctuation or Free Type moves its bar up a step,
              and every miss moves it back one. A full bar is mastered.
            </p>
            <Bar steps={filled} total={total} label="All punctuation" tall />
          </section>

          {marks.map((mark) => {
            const info = MARKS[mark.mark] ?? { title: mark.mark, about: "" };
            return (
              <section key={mark.mark}>
                <div className="flex items-baseline justify-between gap-4">
                  <h3 className={HEADING}>{info.title}</h3>
                  <span className="text-[1.1rem]">
                    {mark.steps >= data.steps
                      ? "mastered"
                      : `${mark.steps} / ${data.steps}`}
                  </span>
                </div>
                {info.about && <p className="mt-0 mb-3 text-[1.1rem]">{info.about}</p>}
                <Bar steps={mark.steps} total={data.steps} label={info.title} />
              </section>
            );
          })}
        </div>
      )}

      {error && <p className="mt-4 text-[#ff7a70]">{error}</p>}
    </>
  );
}
