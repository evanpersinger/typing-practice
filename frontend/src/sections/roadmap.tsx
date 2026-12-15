// The road. Stops sit on it with one blank square between each pair, so they
// read as places along a road rather than a progress bar cut into parts. Stop 0
// is the start square, marked S, and the numbered sections run on from there.
// Both numbers are placeholders: what a section actually is, and how far you've
// really got, are the next thing to work out. Nothing here is stored or fetched
// yet, so you're on S every time, and this section has no state of its own: it
// takes nothing and holds nothing.
const ROADMAP_SECTIONS = 6;
const ROADMAP_POSITION = 0;

// Every cell is the same size whether it holds a section or is blank road, so
// the squares stay evenly spaced without a gap doing the work: the blank cell
// is the gap.
const ROAD_SQUARE =
  "flex size-[224px] shrink-0 items-start justify-center pt-6 " +
  "text-[2.6rem] font-semibold";

// One colour per stop, cool at the start and warm at the finish. Deliberately
// not a theme: what a section actually is hasn't been settled, and naming the
// colours would decide that by the back door. For now they say how far along
// the road a square sits and nothing else, so any one of them can be swapped
// later without the rest meaning something different.
//
// One entry per stop, so this has to stay ROADMAP_SECTIONS + 1 long.
//
// Set as a style rather than a utility class: a colour picked out of an array
// can't be written as a literal, and Tailwind only generates rules for literals
// it can find in the source.
const ROAD_COLORS = [
  "#7d827e", // S. The app's own grey, outside the ramp: a start isn't progress.
  "#5b8fc7",
  "#4da39a",
  "#6fae5e",
  "#c2a878",
  "#d08b4a",
  "#c85f4e",
];

// A square you haven't reached yet shows its colour at this alpha over the
// road, so the ramp is legible the whole way along but only the road behind
// you is at full strength. Hex rather than a separate list of rgba strings, so
// there's one place a colour is written down.
const ROAD_DIM = "59"; // 35%

// The square between two stops. Drawn rather than left as bare road, so it
// reads as a square you drive over on the way rather than a gap between two.
// Pitched between the road and a stop: visible as a square, never mistaken for
// one you have to finish.
const ROAD_BLANK = `${ROAD_SQUARE} bg-[#3a3f3c]`;

/**
 * The whole Roadmap screen (the Progress tab). One cell per square, blanks
 * included, so the stops line up on a fixed pitch.
 *
 * The band holds still and the cells scroll inside it, because the road is
 * longer than most windows and the page shouldn't be dragged sideways with it.
 */
export function Roadmap() {
  return (
    <div className="max-w-full overflow-x-auto rounded-2xl bg-[#2a2e2c]">
      <div className="flex w-max items-center px-14 py-14">
        {Array.from({ length: (ROADMAP_SECTIONS + 1) * 2 - 1 }, (_, cell) => {
          // Even cells are stops, odd ones are the blank road between them.
          const stop = cell % 2 === 0 ? cell / 2 : null;
          if (stop === null) {
            return <div key={cell} className={ROAD_BLANK} />;
          }
          // Everything up to and including the square you're on counts as
          // reached, so the road fills in behind you.
          const reached = stop <= ROADMAP_POSITION;
          return (
            <div
              key={cell}
              className={`${ROAD_SQUARE} ${
                reached ? "text-[#1e2220]" : "text-[#7d827e]"
              } ${stop === ROADMAP_POSITION ? "border-2 border-white" : ""}`}
              style={{
                backgroundColor: reached
                  ? ROAD_COLORS[stop]
                  : `${ROAD_COLORS[stop]}${ROAD_DIM}`,
              }}
            >
              {stop === 0 ? "S" : stop}
            </div>
          );
        })}
      </div>
    </div>
  );
}
