import { act } from "react";
import { createRoot } from "react-dom/client";

// React only expects act() in tests when this is set, and warns on every update otherwise
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

/** Run a hook inside a throwaway component, for tests. `current` is whatever it
 *  returned on its latest render. */
export function renderHook<T>(hook: () => T): { current: T } {
  const result = {} as { current: T };
  function Probe() {
    result.current = hook();
    return null;
  }
  act(() => createRoot(document.createElement("div")).render(<Probe />));
  return result;
}
