// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { ProfilePicker } from "./ProfilePicker";
import "./renderHook"; // sets the flag React's act() needs

const SENTENCES = ["Go one.", "Go two.", "Go three."];

it.each([
  { tab: "Practice", start: "Regular practice", enter: false },
  { tab: "Punctuation", start: "Start session", enter: true },
])("$tab sends every sentence again after the last submit fails", async ({ tab, start, enter }) => {
  let submitOk = false;
  const submits: { typed: string }[][] = [];
  vi.stubGlobal("fetch", async (_url: string, init?: RequestInit) => {
    if (init?.method === "POST") {
      submits.push(JSON.parse(init.body as string).results);
      return { ok: submitOk, status: submitOk ? 200 : 500, json: async () => ({}) };
    }
    const drills = SENTENCES.map((sentence) => ({ sentence, target_words: ["go"] }));
    return { ok: true, status: 200, json: async () => ({ drills }) };
  });
  const page = document.createElement("div");
  act(() => createRoot(page).render(<ProfilePicker />));
  const button = (label: string) =>
    [...page.querySelectorAll("button")].find((b) => b.textContent === label);
  const click = (label: string) => act(async () => button(label)!.click());

  await click("Testing");
  await click(tab);
  await click(start);
  for (const sentence of SENTENCES) {
    const input = page.querySelector("input")!;
    // React ignores a value set the plain way, so go through the input's own setter
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    await act(async () => {
      set.call(input, sentence);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    if (enter) {
      await act(async () => {
        input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
      });
    }
  }
  submitOk = true;
  await click("Try again");

  expect(submits.map((sent) => sent.map((s) => s.typed))).toEqual([SENTENCES, SENTENCES]);
  expect(button(start)).toBeDefined();
});
