import { formatCost, formatShare } from "@/lib/format";

export const GATES: Record<string, { title: string; format?: (value: number) => string }> = {
  "origin.official_run": { title: "Finished official run" },
  "origin.commit_on_main": { title: "Commit on main" },
  "origin.data": { title: "Current data" },
  "integrity.files": { title: "Registered files" },
  "integrity.cost": { title: "Cost of the run, measured again", format: formatCost },
  "useful.cost": { title: "Cost as a share of approving everything", format: formatShare },
  "not_worse.cost": { title: "Cost against the champion", format: formatCost },
  "not_worse.interval": {
    title: "Upper end of the difference, as a share of the champion cost",
    format: formatShare,
  },
};

export const gateTitle = (name: string): string => GATES[name]?.title ?? name;
