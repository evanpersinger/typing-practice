// @vitest-environment jsdom
import { act } from "react";
import { expect, it, vi } from "vitest";
import { fetchSessionDetail, type SessionDetail } from "../api";
import { renderHook } from "../renderHook";
import { useStats } from "./stats";

vi.mock("../api");

const session = (id: number): SessionDetail => ({
  id,
  started_at: "2027-01-01 10:00:00",
  words: [],
  new_words: [],
  typing: { drills: 0, avg_wpm: 0, char_accuracy: 0 },
});

it("shows the session picked last, even when an earlier one loads after it", async () => {
  const respond: Record<number, () => void> = {};
  vi.mocked(fetchSessionDetail).mockImplementation(
    (id) =>
      new Promise((resolve) => {
        respond[id] = () => resolve(session(id));
      }),
  );
  const stats = renderHook(() => useStats(() => {}));

  act(() => void stats.current.selectSession(1));
  act(() => void stats.current.selectSession(2));
  await act(async () => respond[2]());
  await act(async () => respond[1]());

  expect(stats.current.detail?.id).toBe(2);
});

it("goes back to no session picked when one fails to load", async () => {
  vi.mocked(fetchSessionDetail).mockRejectedValue(new Error("down"));
  const setError = vi.fn();
  const stats = renderHook(() => useStats(setError));

  await act(() => stats.current.selectSession(1));

  expect(stats.current.selectedId).toBe("");
  expect(setError).toHaveBeenLastCalledWith("down");
});
