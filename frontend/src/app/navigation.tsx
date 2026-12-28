import { useId } from "react";
import { NavLink, useLocation } from "react-router";
import { cn } from "@/lib/cn";
import { SECTIONS, type Page, type Section } from "./pages";

function isCurrent(page: Page, pathname: string) {
  if (page.path === "/") return pathname === "/";
  const paths = [page.path, ...(page.aliases ?? [])];
  return paths.some((path) => pathname === path || pathname.startsWith(`${path}/`));
}

function PageLink({ page, onNavigate }: { page: Page; onNavigate: (() => void) | undefined }) {
  const { pathname } = useLocation();
  const active = isCurrent(page, pathname);
  const Icon = page.icon;
  return (
    <NavLink
      to={page.path}
      end={page.path === "/"}
      {...(onNavigate && { onClick: onNavigate })}
      aria-current={active ? "page" : undefined}
      className={cn(
        "relative flex min-h-10 items-center gap-2.5 rounded-lg px-2.5 py-1 text-[0.8125rem] transition-colors lg:min-h-9",
        active
          ? "bg-selected text-link before:bg-series font-medium before:absolute before:inset-y-1.5 before:left-0 before:w-0.5 before:rounded-full"
          : "text-ink-secondary hover:bg-subtle hover:text-ink",
      )}
    >
      <Icon className="size-4 shrink-0" aria-hidden />
      <span className="min-w-0 flex-1">{page.title}</span>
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
        className="text-ink-muted mb-1 px-2.5 text-[0.6875rem] font-medium tracking-wide uppercase"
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
    <nav aria-label="Pages" className="space-y-5">
      {SECTIONS.map((section) => (
        <SectionLinks key={section.name} section={section} onNavigate={onNavigate} />
      ))}
    </nav>
  );
}
