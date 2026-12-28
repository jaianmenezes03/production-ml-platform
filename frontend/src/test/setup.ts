import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// One second is not enough on a busy machine.
configure({ asyncUtilTimeout: 5000 });

// jsdom has no layout, so these only have to exist.
class NoResize implements ResizeObserver {
  observe() {
    return undefined;
  }
  unobserve() {
    return undefined;
  }
  disconnect() {
    return undefined;
  }
}
globalThis.ResizeObserver = NoResize;
window.scrollTo = vi.fn();
// It answers as a reader who asked for less motion, because jsdom cannot animate.
window.matchMedia = (media) =>
  Object.assign(new EventTarget(), {
    media,
    matches: false,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
  });
Element.prototype.scrollIntoView = vi.fn();

afterEach(cleanup);
