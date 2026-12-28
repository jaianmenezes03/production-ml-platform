import { ChevronRight } from "lucide-react";
import { Link } from "react-router";
import { breadcrumbs } from "./pages";

export function Breadcrumbs({ pathname }: { pathname: string }) {
  const crumbs = breadcrumbs(pathname);
  if (crumbs.length === 0) return null;
  return (
    <nav aria-label="Breadcrumb" className="mb-3">
      <ol className="flex min-w-0 items-center gap-1.5 text-[0.8125rem]">
        {crumbs.map(({ title, path }) =>
          path === undefined ? (
            <li key={title} className="flex min-w-0 items-center gap-1.5">
              <ChevronRight className="text-ink-secondary size-3.5 shrink-0" aria-hidden />
              <span aria-current="page" className="truncate font-medium">
                {title}
              </span>
            </li>
          ) : (
            <li key={title}>
              <Link to={path} className="text-ink-secondary hover:text-ink whitespace-nowrap">
                {title}
              </Link>
            </li>
          ),
        )}
      </ol>
    </nav>
  );
}
