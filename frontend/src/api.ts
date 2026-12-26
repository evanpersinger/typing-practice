// Same-origin. The dev server proxies /api to the backend (vite.config.ts), so
// the port lives in one place instead of being baked into the app code.
const API_BASE = "/api";

/** Which world you're in. `personal` is your real data; `testing` is a separate
 *  database you can throw junk at. The backend keys off the header below. */
export type Profile = "personal" | "testing";

// Deliberately not persisted. The app asks every time it loads, so you can't
// come back tomorrow and start feeding junk into your real numbers because a
// setting remembered something you forgot.
let profile: Profile = "personal";

export function setProfile(next: Profile): void {
  profile = next;
}

function headers(extra: Record<string, string> = {}): Record<string, string> {
  return { "X-Profile": profile, ...extra };
}

export interface Drill {
  sentence: string;
  target_words: string[];
}

interface DrillsResponse {
  drills: Drill[];
  /** Set when the model failed and `drills` are your words on their own: why,
   *  ready to show. */
  fallback?: string;
}

export interface PunctuationDrill {
  sentence: string;
}

interface PunctuationDrillResult {
  sentence: string;
  typed: string;
}

export interface WordResult {
  word: string;
  typed: string;
  correct: boolean;
}

/** One finished sentence. The backend does the grading, so this carries what
 *  you typed and which words the sentence was written to drill. */
interface DrillResult {
  sentence: string;
  typed: string;
  duration_ms: number;
  target_words: string[];
}

export interface WordStat {
  word: string;
  attempts: number;
  misses: number;
  streak: number;
  status: string;
  source: string;
  last_seen: string | null;
  /** Every wrong spelling you've typed for it, most frequent first. */
  typos: string[];
}

/** `char_accuracy` is a whole percent: correct characters out of typed ones. */
export interface TypingStats {
  drills: number;
  avg_wpm: number;
  char_accuracy: number;
}

/** One row of the punctuation table: a mark and how you've missed it. `total`
 *  is the three kinds added up, worst first as the backend sends them. */
export interface PunctuationStat {
  mark: string;
  missing: number;
  extra: number;
  wrong: number;
  total: number;
}

/** All-time Free Type totals, kept apart from Practice's. `accuracy` is a
 *  whole percent. */
export interface FreeTypeStats {
  words: number;
  accuracy: number;
  avg_wpm: number;
}

/** The same wrong spelling of a word, made `times` times across Practice, One
 *  word practice and Free Type. Most often first, as the backend sends them. */
export interface RepeatedTypo {
  word: string;
  typed: string;
  times: number;
}

export interface StatsResponse {
  words: WordStat[];
  repeated_typos: RepeatedTypo[];
  typing: TypingStats;
  punctuation: PunctuationStat[];
  free_type: FreeTypeStats;
}

export interface NewWord {
  word: string;
  reason: string;
}

interface AddWordResponse {
  word: string;
  /** False when the word was already on your list. Not a failure. */
  added: boolean;
}

export interface SessionSummary {
  id: number;
  started_at: string;
}

/** One day you practiced, for the Stats charts. `day` is a local YYYY-MM-DD.
 *  `wpm` is null on a day with attempts but no timed sentence. */
export interface DayProgress {
  day: string;
  accuracy: number;
  wpm: number | null;
}

export interface SessionDetail {
  id: number;
  started_at: string;
  words: WordResult[];
  new_words: NewWord[];
  typing: TypingStats;
}

/** The model that writes your sentences. */
export interface ActiveModel {
  provider: string;
  model: string;
}

/** One row of the Models tab. `ready` is false when the provider's API key is
 *  missing, or for local, when Ollama has nothing to run. */
export interface ModelProvider {
  provider: string;
  ready: boolean;
  /** Model id to the name on its button, in button order. */
  models: Record<string, string>;
}

export interface ModelsResponse {
  active: ActiveModel;
  providers: ModelProvider[];
}

/** The backend's `detail` (e.g. "ANTHROPIC_API_KEY is not set") beats a bare
 *  status code. Falls back to the code when the body isn't JSON. */
async function failure(res: Response, fallback: string): Promise<Error> {
  const body = await res.json().catch(() => null);
  return new Error(body?.detail ?? `${fallback} (${res.status})`);
}

/** With `repeat`, one random weak word in every sentence instead. */
export async function fetchDrills(repeat = false): Promise<DrillsResponse> {
  const query = repeat ? "?repeat=true" : "";
  const res = await fetch(`${API_BASE}/drills${query}`, { headers: headers() });
  if (!res.ok) throw await failure(res, "Failed to load drills");
  return res.json();
}

/** Free Type's word pool. Plain strings, not drills: there's no sentence to
 *  grade against and no target words to pick out, just the word itself. */
export async function fetchFreeWords(): Promise<string[]> {
  const res = await fetch(`${API_BASE}/free-words`, { headers: headers() });
  if (!res.ok) throw new Error(`Failed to load words (${res.status})`);
  const data = await res.json();
  return data.words;
}

export async function fetchStats(): Promise<StatsResponse> {
  const res = await fetch(`${API_BASE}/stats`, { headers: headers() });
  if (!res.ok) throw new Error(`Failed to load stats (${res.status})`);
  return res.json();
}

export async function fetchSessions(): Promise<SessionSummary[]> {
  const res = await fetch(`${API_BASE}/sessions`, { headers: headers() });
  if (!res.ok) throw new Error(`Failed to load sessions (${res.status})`);
  const data = await res.json();
  return data.sessions;
}

export async function fetchProgress(): Promise<DayProgress[]> {
  const res = await fetch(`${API_BASE}/progress`, { headers: headers() });
  if (!res.ok) throw new Error(`Failed to load progress (${res.status})`);
  const data = await res.json();
  return data.days;
}

/** One punctuation mark's bar on the Progress tab: `steps` filled out of the
 *  response's `steps`, in the order the tab shows them. */
export interface MarkMastery {
  mark: string;
  steps: number;
}

/** One sentence length on the Progress tab: `steps` filled out of the
 *  response's `phrase_steps`. Every length from 3 words to your longest. */
export interface PhraseLevel {
  words: number;
  steps: number;
}

/** One word length on the Progress tab, in letters: `steps` filled out of the
 *  response's `word_steps`. The last one also holds every longer word. */
export interface WordLevel {
  letters: number;
  steps: number;
}

export interface MasteryResponse {
  steps: number;
  punctuation: MarkMastery[];
  word_steps: number;
  words: WordLevel[];
  phrase_steps: number;
  phrases: PhraseLevel[];
}

export async function fetchMastery(): Promise<MasteryResponse> {
  const res = await fetch(`${API_BASE}/mastery`, { headers: headers() });
  if (!res.ok) throw new Error(`Failed to load your progress (${res.status})`);
  return res.json();
}

export async function fetchModels(): Promise<ModelsResponse> {
  const res = await fetch(`${API_BASE}/models`, { headers: headers() });
  if (!res.ok) throw await failure(res, "Failed to load models");
  return res.json();
}

/** Lasts until the backend restarts. Returns the model now in use. */
export async function setActiveModel(choice: ActiveModel): Promise<ActiveModel> {
  const res = await fetch(`${API_BASE}/models/active`, {
    method: "PUT",
    headers: headers({ "Content-Type": "application/json" }),
    body: JSON.stringify(choice),
  });
  // The backend says why it refused ("OPENAI_API_KEY is not set…").
  if (!res.ok) throw await failure(res, "Failed to switch models");
  return res.json();
}

export async function fetchSessionDetail(id: number): Promise<SessionDetail> {
  const res = await fetch(`${API_BASE}/sessions/${id}`, { headers: headers() });
  if (!res.ok) throw new Error(`Failed to load that session (${res.status})`);
  return res.json();
}

export async function addWord(word: string): Promise<AddWordResponse> {
  const res = await fetch(`${API_BASE}/words`, {
    method: "POST",
    headers: headers({ "Content-Type": "application/json" }),
    body: JSON.stringify({ word }),
  });
  // The backend says exactly what's wrong with the word ("One word only…").
  if (!res.ok) throw await failure(res, "Failed to add word");
  return res.json();
}

/** One graded Free Type word, saved the moment it's graded. */
export async function saveFreeTypeWord(result: {
  word: string;
  typed: string;
  correct: boolean;
  duration_ms: number;
}): Promise<void> {
  const res = await fetch(`${API_BASE}/free-type-words`, {
    method: "POST",
    headers: headers({ "Content-Type": "application/json" }),
    body: JSON.stringify(result),
  });
  if (!res.ok) throw new Error(`Failed to save a Free Type word (${res.status})`);
}

export async function removeWord(word: string): Promise<void> {
  const res = await fetch(`${API_BASE}/words/${encodeURIComponent(word)}`, {
    method: "DELETE",
    headers: headers(),
  });
  // A 404 means it was already removed (another tab, a double click): the word is
  // gone either way, so the caller refreshes instead of showing an error.
  if (!res.ok && res.status !== 404) {
    throw new Error(`Failed to remove word (${res.status})`);
  }
}

/** `oneWord` keeps only the drilled word's streak: no wpm, accuracy, or other words. */
export async function submitResults(
  results: DrillResult[],
  oneWord = false,
): Promise<void> {
  const res = await fetch(`${API_BASE}/results`, {
    method: "POST",
    headers: headers({ "Content-Type": "application/json" }),
    body: JSON.stringify({ results, one_word: oneWord }),
  });
  if (!res.ok) throw new Error(`Failed to submit results (${res.status})`);
}

export async function fetchPunctuationDrills(): Promise<{
  drills: PunctuationDrill[];
}> {
  const res = await fetch(`${API_BASE}/punctuation-drills`, {
    headers: headers(),
  });
  if (!res.ok) throw await failure(res, "Failed to fetch punctuation drills");
  return res.json();
}

/** Only the sentence and what you typed. The backend grades it, same as Practice. */
export async function submitPunctuationResults(
  results: PunctuationDrillResult[],
): Promise<void> {
  const res = await fetch(`${API_BASE}/punctuation-results`, {
    method: "POST",
    headers: headers({ "Content-Type": "application/json" }),
    body: JSON.stringify({ results }),
  });
  if (!res.ok) {
    throw new Error(`Failed to submit punctuation results (${res.status})`);
  }
}
