import { ChevronRight } from "lucide-react";
import { Link } from "react-router";
import { cn } from "@/lib/cn";
import { breadcrumbs } from "./pages";

/** On a phone only the current page fits. */
export function Breadcrumbs({ pathname }: { pathname: string }) {
  const crumbs = breadcrumbs(pathname);
  return (
    <nav aria-label="Breadcrumb" className="min-w-0 flex-1">
      <ol className="flex min-w-0 items-center gap-1.5">
        {crumbs.map(({ title, path }, index) => {
          const current = index === crumbs.length - 1;
          return (
            <li
              key={title}
              className={cn("items-center gap-1.5", current ? "flex min-w-0" : "hidden sm:flex")}
            >
              {index > 0 && (
                <ChevronRight
                  className="text-ink-secondary hidden size-3.5 shrink-0 sm:block"
                  aria-hidden
                />
              )}
              {path === undefined ? (
                <span
                  {...(current && { "aria-current": "page" })}
                  className={cn("truncate", current ? "font-medium" : "text-ink-secondary")}
                >
                  {title}
                </span>
              ) : (
                <Link to={path} className="text-ink-secondary hover:text-ink whitespace-nowrap">
                  {title}
                </Link>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
