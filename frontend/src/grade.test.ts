import { describe, expect, it } from "vitest";
import { nearEnd, reachedEnd, stripMarks } from "./grade";

describe("stripMarks", () => {
  it.each([
    ["Separate,", "Separate"], // case stays, the wrong one is a miss
    ['"WAIT', "WAIT"],
    ["(maybe)", "maybe"],
    ["can't.", "can't"],
    ["well-known,", "well-known"],
    ["'separate", "separate"], // a stray apostrophe at the start or end is punctuation, as in the backend
    ["separate'", "separate"],
  ])("turns %s into %s", (raw, expected) => {
    expect(stripMarks(raw)).toBe(expected);
  });
});

describe("reachedEnd", () => {
  it.each([
    ["Keep it.", "Keep it.", true],
    ["keep it.", "Keep it.", true], // a miss earlier on still reaches the end
    ["keep iT", "keep it", false], // the last character in the wrong case is a wrong one
    ["Keeep it.", "Keep it.", true], // an extra letter early, then the period
    ["Keep it", "Keep it.", false], // one short, period not typed yet
    ["Keeep it", "Keep it.", false], // long enough, but not on the last character
    ["Keep it,", "Keep it.", false], // wrong final character
    ["Mrs.", "Mrs. Smith left.", false], // a mid-sentence period is not the end
    ["A greatt succes", "A great success", false], // long enough, but only one of the two s's
    ["A greatt success", "A great success", true],
  ])("typed %j against %j is %s", (typed, sentence, expected) => {
    expect(reachedEnd(typed, sentence)).toBe(expected);
  });
});

describe("nearEnd", () => {
  it.each([
    ["Keep the two files seprate.", "Keep the two files separate.", true], // a letter left out
    ["We need eggs milk and bread", "We need eggs, milk, and bread.", true], // every mark left out
    ["Keep the two", "Keep the two files separate.", false], // Enter pressed too early
    ["Keep the two                ", "Keep the two files separate.", false], // spaces don't count
    ["", "Keep the two files separate.", false],
  ])("typed %j against %j is %s", (typed, sentence, expected) => {
    expect(nearEnd(typed, sentence)).toBe(expected);
  });
});
