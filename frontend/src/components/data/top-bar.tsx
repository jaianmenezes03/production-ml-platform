import { createContext, use, type ReactNode } from "react";
import { createPortal } from "react-dom";

/** The place of the top bar that belongs to the page, because only the page knows its source. */
export const TopBarSlot = createContext<HTMLElement | null>(null);

export function InTopBar({ children }: { children: ReactNode }) {
  const slot = use(TopBarSlot);
  return slot && createPortal(children, slot);
}
