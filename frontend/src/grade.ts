/** Strip surrounding punctuation so "separate," == "separate". Case stays, since
 *  the wrong case is a miss. Free Type's board uses it; Practice is graded by
 *  the backend. An apostrophe at either end goes too ("'separate" ==
 *  "separate", like the backend's strip_marks), but one inside a word stays:
 *  "can't" is one word. */
export function stripMarks(word: string): string {
  return word.replace(/^[^a-z0-9]+|[^a-z0-9]+$/gi, "");
}

/** Whether you've typed the whole sentence: at least as many characters as it
 *  has, ending on its last one. Both halves matter. The length is what stops a
 *  period in the middle of a sentence ("Mrs.") ending it early, and the last
 *  character is what keeps one extra letter earlier on from ending it a
 *  character short. */
export function reachedEnd(typed: string, sentence: string): boolean {
  return (
    typed.length >= sentence.length && typed.slice(-1) === sentence.slice(-1)
  );
}
