// @vitest-environment jsdom
import { act, type ChangeEvent } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fetchDrills, submitResults } from "../api";
import { renderHook } from "../renderHook";
import { usePractice } from "./practice";

vi.mock("../api");

const SENTENCE = "abc";

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchDrills).mockResolvedValue({
    words: ["abc"],
    drills: [{ sentence: SENTENCE, target_words: ["abc"] }],
  });
  vi.mocked(submitResults).mockResolvedValue({
    new_words: [],
    typing: { drills: 1, avg_wpm: 0, char_accuracy: 100 },
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

/** The time saved for the sentence when its letters are typed at these clock
 *  readings, one each. The sentence appears at 0. */
async function sentenceTime(keystrokes: number[]): Promise<number> {
  const now = vi.spyOn(Date, "now").mockReturnValue(0);
  const practice = renderHook(() => usePractice(true, () => {}));
  await act(() => practice.current.start());

  for (const [i, time] of keystrokes.entries()) {
    now.mockReturnValue(time);
    const value = SENTENCE.slice(0, i + 1);
    await act(async () =>
      practice.current.handleChange({ target: { value } } as ChangeEvent<HTMLInputElement>),
    );
  }

  return vi.mocked(submitResults).mock.calls[0][0][0].duration_ms;
}

describe("usePractice's clock", () => {
  it("starts on the first keystroke, not when the sentence appears", async () => {
    expect(await sentenceTime([10_000, 10_500, 11_000])).toBe(1_000);
  });

  it("adds at most five seconds for a pause between keystrokes", async () => {
    expect(await sentenceTime([0, 1_000, 21_000])).toBe(6_000);
  });
});
