import { useState } from "react";
import {
  fetchModels,
  setActiveModel,
  type ActiveModel,
  type ModelsResponse,
} from "../api";
import { BLURB, CHOICE_OFF, CHOICE_ON, HEADING, TITLE } from "../ui";

// Each provider's heading, and what to do when its buttons are greyed out.
// Keyed by the backend's provider names. One missing here still gets its row,
// under its backend name.
const PROVIDERS: Partial<Record<string, { title: string; fix: string }>> = {
  local: {
    title: "Ollama",
    fix: "No models found. Open Ollama, or pull a model, then come back to this tab.",
  },
  anthropic: {
    title: "Anthropic",
    fix: "Add ANTHROPIC_API_KEY to .env and restart the backend to use these.",
  },
  openai: {
    title: "OpenAI",
    fix: "Add OPENAI_API_KEY to .env and restart the backend to use these.",
  },
};

const GREYED_OUT = "disabled:cursor-not-allowed disabled:opacity-40";

/** The Models tab's list and which one is on. Fetched fresh on every open, so a
 *  model you just pulled shows up. The one hook with no reset: the model is the
 *  backend's, the same whichever profile you're in. */
export function useModels(setError: (message: string | null) => void) {
  const [data, setData] = useState<ModelsResponse | null>(null);

  async function open() {
    try {
      setData(await fetchModels());
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load the models.");
    }
  }

  async function pick(choice: ActiveModel) {
    setError(null);
    try {
      const active = await setActiveModel(choice);
      setData((current) => current && { ...current, active });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not switch models.");
    }
  }

  return { data, open, pick };
}

type ModelsState = ReturnType<typeof useModels>;

/** One button per model, a row per provider. The one in use is filled in. */
export function Models({
  state,
  error,
}: {
  state: ModelsState;
  error: string | null;
}) {
  const { data, pick } = state;

  return (
    <>
      {data === null && !error && <p>Loading the models…</p>}

      {data && (
        <div className="flex flex-col gap-8">
          <section>
            <h2 className={TITLE}>Models</h2>
            <p className={BLURB}>
              Pick which model writes your Practice and Punctuation sentences,
              starting with your next session. Restarting the backend goes back
              to the one set in .env. The testing profile uses canned sentences,
              so your pick only matters in personal.
            </p>
          </section>

          {data.providers.map(({ provider, ready, models }) => {
            const info = PROVIDERS[provider];
            return (
              <section key={provider}>
                <h3 className={HEADING}>{info?.title ?? provider}</h3>
                {!ready && info && <p className={BLURB}>{info.fix}</p>}
                <div className="flex flex-wrap gap-3">
                  {Object.entries(models).map(([model, label]) => {
                    const on =
                      data.active.provider === provider &&
                      data.active.model === model;
                    return (
                      <button
                        key={model}
                        className={`${on ? CHOICE_ON : CHOICE_OFF} ${GREYED_OUT}`}
                        aria-pressed={on}
                        disabled={!ready}
                        onClick={() => void pick({ provider, model })}
                      >
                        {label}
                      </button>
                    );
                  })}
                </div>
              </section>
            );
          })}
        </div>
      )}

      {error && <p className="mt-4 text-[#ff7a70]">{error}</p>}
    </>
  );
}
