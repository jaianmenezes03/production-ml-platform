import { useId } from "react";
import { NavLink } from "react-router";
import { useDesignFixture } from "@/components/data/design-profile";
import { cn } from "@/lib/cn";
import { SECTIONS, type Page, type Section } from "./pages";

function PageLink({
  page: { path, title, icon: Icon, missing },
  onNavigate,
}: {
  page: Page;
  onNavigate: (() => void) | undefined;
}) {
  const fixture = useDesignFixture();
  const count = fixture?.counts[path];
  return (
    <NavLink
      to={path}
      end={path === "/"}
      {...(onNavigate && { onClick: onNavigate })}
      className={({ isActive }) =>
        cn(
          "relative flex min-h-10 items-center gap-3.5 rounded-lg px-3.5 py-1 transition-colors",
          isActive
            ? "bg-selected text-link before:bg-link font-semibold before:absolute before:inset-y-0 before:left-0 before:w-[3px] before:rounded-full"
            : "text-ink hover:bg-subtle",
        )
      }
    >
      <Icon className="size-[1.125rem] shrink-0" aria-hidden />
      <span className="min-w-0 flex-1">{title}</span>{" "}
      {count !== undefined && (
        <span className="bg-rose-soft text-rose rounded-full px-2 py-0.5 text-xs font-medium tabular-nums">
          {count}
          <span className="sr-only"> waiting, illustrative</span>
        </span>
      )}
      {missing && !fixture && (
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
      <p
        id={label}
        className="text-ink-secondary mb-1.5 px-3.5 text-xs font-medium tracking-wider uppercase"
      >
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
    <nav aria-label="Pages" className="space-y-6">
      {SECTIONS.map((section) => (
        <SectionLinks key={section.name} section={section} onNavigate={onNavigate} />
      ))}
    </nav>
  );
}
