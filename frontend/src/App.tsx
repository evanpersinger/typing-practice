import { useEffect, useRef, useState } from "react";
import { setProfile, type Profile } from "./api";
import { FreeType, useFreeType } from "./sections/freeType";
import { Models, useModels } from "./sections/models";
import { Practice, usePractice } from "./sections/practice";
import { Progress, useProgress } from "./sections/progress";
import { Punctuation, usePunctuation } from "./sections/punctuation";
import { Stats, useStats } from "./sections/stats";
import { Words, useWords } from "./sections/words";

type Tab =
  | "practice"
  | "punctuation"
  | "stats"
  | "words"
  | "free"
  | "roadmap"
  | "models";

// The nav buttons. Boxes rather than underlined text, so the active one is
// a faint fill instead of a border: the border is on all of them now. Only the
// inactive ones take a hover fill, since two bg utilities on one element resolve
// by stylesheet order and the active tab would flicker lighter on hover.
// Warm sand rather than white, so the chrome you navigate with never reads as
// the words you're being tested on. The literal has to be written out at each
// use: Tailwind scans the source for class strings, so a colour interpolated
// from a variable never gets a rule generated for it.
// nowrap so a tight window wraps whole tabs onto a second line rather than
// breaking "Free Type" over two.
const TAB =
  "cursor-pointer rounded-lg border border-[#c2a878] px-5 py-2 " +
  "text-[1.5rem] whitespace-nowrap text-[#c2a878] no-underline";
const TAB_ON = `${TAB} bg-[#c2a878]/15`;
const TAB_OFF = `${TAB} hover:bg-[#c2a878]/8`;

// The way out of whichever session you're in. Pinned to the bottom-right, out
// of the way of the words: a way out, not an invitation.
const END_BUTTON =
  "absolute right-10 bottom-7 cursor-pointer rounded-lg border border-white " +
  "px-8 py-3.5 text-[1.4rem] text-white no-underline hover:bg-white/8";

// How long after typing Enter and Space won't start a new session.
const STRAY_KEY_MS = 500;

export default function App() {
  // Null until you've picked one, which is the whole point: there's no default
  // to fall through, so nothing can be read or written before you've said which
  // world you're in.
  const [profile, setActiveProfile] = useState<Profile | null>(null);
  const [tab, setTab] = useState<Tab>("practice");
  const [error, setError] = useState<string | null>(null);
  // Free Type keeps its own state in its own file. Called here rather than
  // inside the component so leaving the tab doesn't throw the board away:
  // only the JSX below is conditional, never the state.
  const practice = usePractice(tab === "practice", setError);
  const freeType = useFreeType(tab === "free", setError);
  // Practice's shape without the clock, called here for the same reason:
  // the tab's JSX is conditional, its session isn't.
  const punctuation = usePunctuation(tab === "punctuation", setError);
  // Stats owns the word list because the Words tab reads the same one:
  // one fetch, one copy, so the two screens can never disagree about it.
  const stats = useStats(setError);
  const words = useWords(setError, stats.refresh);
  const progress = useProgress(setError);
  const models = useModels(setError);
  // When you last pressed a key in a text field, so a leftover one can't start
  // a new session.
  const lastTypedAt = useRef(0);

  function chooseProfile(next: Profile) {
    setProfile(next); // every request from here on carries this profile
    setActiveProfile(next);
    setTab("practice");
    setError(null);
    stats.reset();
    progress.reset();
    practice.abandon();
    punctuation.abandon();
    freeType.reset();
  }

  /** Back to the picker. Stats and session state are dropped on the way out, or
   *  you'd be looking at one profile's numbers while typing into another's. */
  function switchProfile() {
    setActiveProfile(null);
    setTab("practice");
    setError(null);
    stats.reset();
    progress.reset();
    practice.abandon();
    punctuation.abandon();
    freeType.reset();
  }

  /** Called on every tab switch, before the tab actually changes. A session
   *  you're mid-typing when you wander off gets thrown away rather than
   *  paused: only a session you see through to the end gets tracked. Reads
   *  `tab`, the one you're leaving, not the one you're headed to, so it works
   *  the same regardless of which button sent you here. */
  function leaveSessionTabs() {
    if (tab === "practice" && practice.phase === "typing") {
      practice.abandon();
    } else {
      practice.stopClock();
    }
    if (tab === "punctuation" && punctuation.phase === "typing") {
      punctuation.abandon();
    }
    // Free Type keeps its board across tab switches, so it pauses rather than
    // being thrown away.
    freeType.stopClock();
  }

  function openPractice() {
    leaveSessionTabs();
    setTab("practice");
    setError(null);
  }

  async function openStats() {
    leaveSessionTabs();
    setTab("stats");
    setError(null);
    await stats.open();
  }

  // The Progress tab. Refetched on every open, so the bars include the session
  // you just finished.
  async function openRoadmap() {
    leaveSessionTabs();
    setTab("roadmap");
    setError(null);
    await progress.open();
  }

  /** The plain list of what you're working on. Shares the stats endpoint rather
   *  than adding one of its own, and skips the sessions fetch that Stats needs:
   *  there's no session dropdown on this tab. */
  async function openWords() {
    leaveSessionTabs();
    setTab("words");
    setError(null);
    await words.open();
  }

  async function openModels() {
    leaveSessionTabs();
    setTab("models");
    setError(null);
    await models.open();
  }

  /** Open the tab without starting anything, same as Practice. Switching tabs
   *  mid-thought shouldn't begin a session you didn't ask for. */
  function openFreeType() {
    leaveSessionTabs();
    setTab("free");
    setError(null);
  }

  function openPunctuation() {
    leaveSessionTabs();
    setTab("punctuation");
    setError(null);
  }

  // The list screens and the start screen sit at the top. Everything else stays
  // centered, so a sentence you're typing lands under your eyes. Loading holds
  // the start screen's position, since it's still the start screen on display.
  const cardClass =
    tab === "words" || tab === "roadmap" || tab === "models"
      ? // Uncapped, unlike every other screen, so the board and the add-a-word
        // panel, Progress's boxes, and the model buttons get the full window
        // width. The top margin is the gap under the tab bar, which sits above
        // every screen in the page's column.
        "w-full self-start mt-17"
      : tab === "stats"
        ? // Stats reads like a page, not a prompt, so it starts top-left. Same
          // gap under the tab bar as the other tabs.
          "mx-0 mt-17 mb-0 w-full max-w-[880px] self-start"
        : tab === "free"
          ? freeType.phase === "typing"
            ? // No width cap: the card takes its width from the board. Pinned to
              // the top rather than centred, because the board is taller than
              // the window now and centring it hangs the stats off the top,
              // out of view.
              "mx-auto mt-17 mb-0 self-start"
            : "mx-auto mt-49 mb-0 w-full max-w-[880px] self-start"
          : tab === "punctuation"
            ? punctuation.phase === "typing"
              ? // Same width as the practice sentence, for the same reason.
                "m-auto w-full max-w-[1200px]"
              : // Start screen, spinner, and the submitting line are all two
                // short lines, so they sit where Practice's start screen sits.
                "mx-auto mt-49 mb-0 w-full max-w-[880px] self-start"
          : practice.phase === "idle" || practice.phase === "loading"
          ? // The start screen is two short lines; centering them leaves the
            // button floating in an empty page, so it sits high instead.
            "mx-auto mt-49 mb-0 w-full max-w-[880px] self-start"
          : practice.phase === "typing"
            ? // Centered, so the sentence you're typing lands under your eyes.
              // Auto margins rather than align-items, which clips the top of
              // anything taller than the viewport. Wider than every other screen
              // because of the size the sentence is set at: at the usual 880px an
              // ordinary sentence broke over four lines.
              "m-auto w-full max-w-[1200px]"
            : // Submitting: one line, at the width the rest of the app reads at.
              "m-auto w-full max-w-[880px]";

  // Each mode says its own piece, and only while you're not typing: mid-sentence
  // it's one more thing on screen competing with the words. Off the typing
  // screen it's always there, so it can't go missing on the tab you came back to.
  const endTyping =
    tab === "practice" && practice.phase === "typing"
      ? practice.end
      : tab === "punctuation" && punctuation.phase === "typing"
        ? punctuation.end
        : tab === "free" && freeType.phase === "typing"
          ? freeType.reset
          : null;

  // Keyboard flow. Esc ends the session you're in; off the typing screens,
  // Enter or Space starts one and 1-7 switch tabs. Nothing but Esc is bound
  // while typing, and nothing at all while a text field has focus, so the keys
  // can't steal characters. Enter and Space also stand down for a focused
  // button, which they would otherwise press a second time. Re-bound every
  // render rather than memoised: the handlers close over this render's state.
  useEffect(() => {
    if (profile === null) return;
    function onKey(e: KeyboardEvent) {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === "Escape") {
        if (endTyping) {
          e.preventDefault();
          endTyping();
        }
        return;
      }
      const el = e.target as HTMLElement | null;
      if (el && el.closest("input, textarea, select, [contenteditable]")) {
        lastTypedAt.current = Date.now();
        return;
      }
      if (endTyping) return;
      const tabs = [
        openPractice,
        openFreeType,
        openPunctuation,
        openRoadmap,
        openStats,
        openWords,
        openModels,
      ];
      const n = Number(e.key);
      if (n >= 1 && n <= tabs.length) {
        e.preventDefault();
        void tabs[n - 1]();
        return;
      }
      if (el && el.closest("button")) return;
      if (e.key === "Enter" || e.key === " ") {
        const start =
          tab === "practice" && practice.phase === "idle"
            ? practice.start
            : tab === "punctuation" && punctuation.phase === "idle"
              ? punctuation.start
              : tab === "free" && freeType.phase === "idle"
                ? freeType.start
                : null;
        if (start) {
          e.preventDefault();
          // A held key, or one typed out of habit after the last sentence
          const stray =
            e.repeat || Date.now() - lastTypedAt.current < STRAY_KEY_MS;
          if (!stray) void start();
        }
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  if (profile === null) {
    return (
      // pt-15 stands in for the tab bar this screen doesn't have, so the
      // buttons stay centred where they were when the bar was out of the flow.
      <div className="m-auto w-full max-w-[1200px] pt-15">
        {/* The one screen where the buttons are the whole page, so they get to
            be real boxes rather than the text links used everywhere else. A
            faint fill on hover rather than the usual fade, since fading a box
            this size takes the label with it. */}
        <div className="flex flex-wrap gap-6">
          <button
            onClick={() => chooseProfile("testing")}
            className="flex-1 cursor-pointer rounded-xl border border-white px-6 py-[130px] text-[4.8rem] text-white no-underline hover:bg-white/8"
          >
            Testing
          </button>
          <button
            onClick={() => chooseProfile("personal")}
            className="flex-1 cursor-pointer rounded-xl border border-white px-6 py-[130px] text-[4.8rem] text-white no-underline hover:bg-white/8"
          >
            Personal
          </button>
        </div>
      </div>
    );
  }

  return (
    <>
      {endTyping && (
        <button className={END_BUTTON} onClick={endTyping}>
          End session
        </button>
      )}

      {/* In the page's flow, not positioned, so the screen under it starts
          below it however tall it gets, and it scrolls away with a long stats
          table. Tabs and the profile button share one row so they can't
          overlap: equal flex-1 sides keep the tabs centred. Below 88rem there
          isn't room for both, so the profile button moves to its own line
          above the tabs. */}
      <header className="flex flex-col items-center gap-4 min-[88rem]:flex-row min-[88rem]:items-start">
        <div className="hidden flex-1 min-[88rem]:block" />
        {/* A mouse click leaves focus on the tab, and a focused button swallows
            Enter and Space. Let go of it, but only for the mouse: `detail` is 0
            when Enter or Space made the click, and then focus should stay put. */}
        <nav
          className="flex flex-wrap justify-center gap-4"
          onClick={(e) => {
            if (e.detail > 0) (e.target as HTMLElement).closest("button")?.blur();
          }}
        >
          <button
            className={tab === "practice" ? TAB_ON : TAB_OFF}
            onClick={openPractice}
          >
            Practice
          </button>
          <button
            className={tab === "free" ? TAB_ON : TAB_OFF}
            onClick={openFreeType}
          >
            Free Type
          </button>
          <button
            className={tab === "punctuation" ? TAB_ON : TAB_OFF}
            onClick={openPunctuation}
          >
            Punctuation
          </button>
          <button
            className={tab === "roadmap" ? TAB_ON : TAB_OFF}
            onClick={openRoadmap}
          >
            Progress
          </button>
          <button
            className={tab === "words" ? TAB_ON : TAB_OFF}
            onClick={openWords}
          >
            Words
          </button>
          <button
            className={tab === "stats" ? TAB_ON : TAB_OFF}
            onClick={openStats}
          >
            Stats
          </button>
          <button
            className={tab === "models" ? TAB_ON : TAB_OFF}
            onClick={openModels}
          >
            Models
          </button>
        </nav>

        {/* Always on screen, because a profile you can't see is a profile you can
            forget you're in. Click it to go back to the picker. */}
        {/* The profile name is a wire value ("testing"), capitalized for display
            only — changing the value would mean changing the header the backend
            keys off, for the sake of a capital letter. */}
        <div className="order-first self-end min-[88rem]:order-none min-[88rem]:flex min-[88rem]:flex-1 min-[88rem]:justify-end min-[88rem]:self-auto">
          <button
            className="cursor-pointer rounded-full border border-white px-5.5 py-2 text-[1.6rem] text-white no-underline capitalize hover:opacity-[0.55]"
            onClick={switchProfile}
          >
            {profile}
          </button>
        </div>
      </header>

      <div className={cardClass}>
        {tab === "practice" && <Practice state={practice} error={error} />}

        {tab === "punctuation" && (
          <Punctuation state={punctuation} error={error} />
        )}

        {tab === "free" && <FreeType state={freeType} error={error} />}

        {tab === "stats" && <Stats state={stats} error={error} />}

        {tab === "roadmap" && <Progress state={progress} error={error} />}

        {tab === "words" && (
          <Words state={words} stats={stats.data} error={error} />
        )}

        {tab === "models" && <Models state={models} error={error} />}
      </div>
    </>
  );
}
