// @vitest-environment jsdom
import { act, type KeyboardEvent } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { addWord, fetchFreeWords, saveFreeTypeWord } from "../api";
import { renderHook } from "../renderHook";
import { useFreeType } from "./freeType";

vi.mock("../api");

// jsdom doesn't implement it, and a new board scrolls to the top
window.scrollTo = () => {};

const WORDS = [
  "alpha",
  "bravo",
  "charlie",
  "delta",
  "echo",
  "foxtrot",
  "golf",
  "hotel",
  "india",
  "juliet",
  "kilo",
  "lima",
];

type FreeType = { current: ReturnType<typeof useFreeType> };

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchFreeWords).mockResolvedValue([...WORDS]);
  vi.mocked(saveFreeTypeWord).mockResolvedValue(undefined);
  vi.mocked(addWord).mockResolvedValue({ word: "alpha", added: true });
});

async function startBoard(): Promise<FreeType> {
  const free = renderHook(() => useFreeType(true, () => {}));
  await act(() => free.current.start());
  return free;
}

/** Type `text` into the word you're on and press space, the way a word ends. */
async function enter(free: FreeType, text: string) {
  act(() => free.current.type(text));
  const space = { key: " ", preventDefault: () => {} } as KeyboardEvent<HTMLInputElement>;
  await act(async () => free.current.handleKeyDown(space));
}

describe("useFreeType", () => {
  it("deals a missed word back in five words later", async () => {
    const free = await startBoard();

    await enter(free, "alphx");

    expect(free.current.rows.flat()[5].word).toBe("alpha");
    expect(addWord).not.toHaveBeenCalled();
  });

  it("counts a word typed in the wrong case as a miss", async () => {
    const free = await startBoard();

    await enter(free, "Alpha");

    expect(saveFreeTypeWord).toHaveBeenCalledWith(
      expect.objectContaining({ word: "alpha", typed: "Alpha", correct: false }),
    );
    expect(free.current.rows.flat()[5].word).toBe("alpha");
  });

  it("adds a word to the weak list on its third miss", async () => {
    const free = await startBoard();

    await enter(free, "alphx"); // dealt back in at 5
    for (const word of WORDS.slice(1, 5)) await enter(free, word);
    await enter(free, "alphx"); // dealt back in at 10
    expect(addWord).not.toHaveBeenCalled();
    for (const word of WORDS.slice(6, 10)) await enter(free, word);
    await enter(free, "alphx");

    expect(addWord).toHaveBeenCalledWith("alpha");
  });
});
