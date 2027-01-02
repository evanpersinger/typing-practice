import { useState } from "react";
import { setProfile, type Profile } from "./api";
import { App } from "./App";

/** Asks which profile, then mounts the app for it. Switching unmounts the app, so
 *  a response still on its way has nowhere to land in the other profile. */
export function ProfilePicker() {
  // Null until you've picked one, which is the whole point: there's no default
  // to fall through, so nothing can be read or written before you've said which
  // world you're in.
  const [profile, setActiveProfile] = useState<Profile | null>(null);

  function chooseProfile(next: Profile) {
    setProfile(next); // every request from here on carries this profile
    setActiveProfile(next);
  }

  if (profile !== null) {
    return <App profile={profile} switchProfile={() => setActiveProfile(null)} />;
  }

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
