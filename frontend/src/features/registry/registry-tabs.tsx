import { NavLink } from "react-router";
import { cn } from "@/lib/cn";

const TABS = [
  { to: "/registry", label: "Versions and attempts" },
  { to: "/registry/runs", label: "Official runs" },
  { to: "/registry/benchmarks", label: "Inference benchmarks" },
];

/** Each view has its own address, so these are links. */
export function RegistryTabs() {
  return (
    <nav aria-label="Views of the registry" className="border-grid mb-5 overflow-x-auto border-b">
      <ul className="flex gap-5">
        {TABS.map(({ to, label }) => (
          <li key={to}>
            <NavLink
              to={to}
              end
              className={({ isActive }) =>
                cn(
                  "flex min-h-10 items-center border-b-2 whitespace-nowrap -outline-offset-2",
                  isActive
                    ? "border-link text-link font-medium"
                    : "text-ink-secondary hover:text-ink border-transparent",
                )
              }
            >
              {label}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}
