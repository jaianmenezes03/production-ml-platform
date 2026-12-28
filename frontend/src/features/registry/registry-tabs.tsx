import { NavLink, useLocation } from "react-router";
import { cn } from "@/lib/cn";

/** Each view has its own address, so these are links. */
export function RegistryTabs() {
  const { pathname } = useLocation();
  const root = pathname.startsWith("/models") ? "/models" : "/registry";
  const tabs = [
    { to: root, label: "Versions and attempts" },
    { to: `${root}/runs`, label: "Official runs" },
    { to: "/registry/benchmarks", label: "Inference benchmarks" },
  ];
  return (
    <nav aria-label="Views of the registry" className="border-grid mb-5 overflow-x-auto border-b">
      <ul className="flex gap-5">
        {tabs.map(({ to, label }) => (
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
