import { useAnimate } from "motion/react-mini";
import { useLayoutEffect, type ReactNode } from "react";

/**
 * What changed because of a selection moves into place. It never fades, so the text can be read
 * from the first frame, and it stays still for a reader who asked for less motion. Give it a `key`
 * that changes with the selection.
 */
export function Settle({ className, children }: { className?: string; children: ReactNode }) {
  const [scope, animate] = useAnimate<HTMLDivElement>();
  useLayoutEffect(() => {
    if (!window.matchMedia("(prefers-reduced-motion: no-preference)").matches) return;
    animate(
      scope.current,
      { transform: ["translateY(6px)", "translateY(0px)"] },
      { duration: 0.18, ease: "easeOut" },
    );
  }, [animate, scope]);
  return (
    <div ref={scope} className={className}>
      {children}
    </div>
  );
}
