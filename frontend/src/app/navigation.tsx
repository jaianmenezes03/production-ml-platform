import { useId } from "react";
import { NavLink } from "react-router";
import { cn } from "@/lib/cn";
import { SECTIONS, type Page, type Section } from "./pages";

function PageLink({
  page: { path, title, icon: Icon, missing },
  onNavigate,
}: {
  page: Page;
  onNavigate: (() => void) | undefined;
}) {
  return (
    <NavLink
      to={path}
      end={path === "/"}
      {...(onNavigate && { onClick: onNavigate })}
      className={({ isActive }) =>
        cn(
          "relative flex min-h-10 items-center gap-2.5 rounded-md px-2.5 py-1 text-[0.8125rem] transition-colors lg:min-h-8",
          isActive
            ? "bg-accent-soft text-link before:bg-link font-medium before:absolute before:inset-y-1.5 before:left-0 before:w-0.5 before:rounded-full"
            : "text-ink-secondary hover:bg-subtle hover:text-ink",
        )
      }
    >
      <Icon className="size-4 shrink-0" aria-hidden />
      <span className="min-w-0 flex-1">{title}</span>{" "}
      {missing && (
        <span className="text-ink-secondary text-[0.6875rem] font-normal whitespace-nowrap">
          <span className="sr-only">Not available yet,</span> {missing.tag}
        </span>
      )}
    </NavLink>
  );
}

function SectionLinks({
  section: { name, pages },
  onNavigate,
}: {
  section: Section;
  onNavigate: (() => void) | undefined;
}) {
  const label = useId();
  return (
    <div>
      <p id={label} className="text-ink-secondary mb-1 px-2.5 text-xs font-medium">
        {name}
      </p>
      <ul aria-labelledby={label} className="space-y-0.5">
        {pages.map((page) => (
          <li key={page.path}>
            <PageLink page={page} onNavigate={onNavigate} />
          </li>
        ))}
      </ul>
    </div>
  );
}

export function Navigation({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <nav aria-label="Pages" className="space-y-5">
      {SECTIONS.map((section) => (
        <SectionLinks key={section.name} section={section} onNavigate={onNavigate} />
      ))}
    </nav>
  );
}
