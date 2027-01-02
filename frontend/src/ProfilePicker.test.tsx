// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { fetchDrills } from "./api";
import { ProfilePicker } from "./ProfilePicker";
import "./renderHook"; // sets the flag React's act() needs

vi.mock("./api");

it("drops a session that was still loading when you switched profile", async () => {
  let respond!: (data: Awaited<ReturnType<typeof fetchDrills>>) => void;
  vi.mocked(fetchDrills).mockReturnValue(new Promise((resolve) => (respond = resolve)));
  const page = document.createElement("div");
  act(() => createRoot(page).render(<ProfilePicker />));
  const click = (label: string) =>
    act(async () =>
      [...page.querySelectorAll("button")].find((b) => b.textContent === label)!.click(),
    );

  await click("Personal");
  await click("Regular practice");
  await click("personal"); // the profile button, back to the picker
  await click("Testing");
  await act(async () => respond({ drills: [{ sentence: "abc", target_words: ["abc"] }] }));

  expect(page.querySelector("input")).toBeNull();
  expect(page.textContent).toContain("Regular practice");
});
