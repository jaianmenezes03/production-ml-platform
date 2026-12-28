import type { Gate } from "@/evidence/schema";
import { cn } from "@/lib/cn";
import { gateTitle } from "./gates";

/** One mark for each gate, in the order of the report. The ones that blocked are also taller. */
export function GateStrip({ gates }: { gates: Gate[] }) {
  const blocked = gates.filter(({ passed }) => !passed).map(({ gate }) => gateTitle(gate));
  return (
    <span
      role="img"
      aria-label={blocked.length === 0 ? "Every gate passed" : `Blocked by ${blocked.join("; ")}`}
      className="inline-flex h-5 items-center gap-1"
    >
      {gates.map(({ gate, passed }) => (
        <span
          key={gate}
          className={cn("w-1.5 rounded-full", passed ? "bg-passed h-2.5" : "bg-blocked h-4")}
        />
      ))}
    </span>
  );
}
