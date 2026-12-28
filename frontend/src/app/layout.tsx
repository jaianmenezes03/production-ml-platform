import { ListIcon } from "@phosphor-icons/react/dist/csr/List";
import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, ScrollRestoration, useLocation } from "react-router";
import { Button } from "@/components/ui/button";
import { Sheet } from "@/components/ui/sheet";
import { cn } from "@/lib/cn";
import { PAGES } from "./pages";

const NAME = "Fraud platform console";

function Navigation({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <nav aria-label="Pages">
      <ul className="space-y-1">
        {PAGES.map(({ path, title, icon: Icon, missing }) => (
          <li key={path}>
            <NavLink
              to={path}
              end={path === "/"}
              {...(onNavigate && { onClick: onNavigate })}
              className={({ isActive }) =>
                cn(
                  "hover:bg-page flex min-h-10 items-center gap-2 rounded-md px-3 py-1.5",
                  isActive && "bg-grid hover:bg-grid font-semibold",
                )
              }
            >
              <Icon weight="duotone" size={20} className="shrink-0" aria-hidden />
              <span>
                {title}
                {missing && (
                  <span className="text-ink-secondary block text-xs font-normal">
                    Not available yet
                  </span>
                )}
              </span>
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}

export function Layout() {
  const [menuOpen, setMenuOpen] = useState(false);
  const { pathname } = useLocation();
  const main = useRef<HTMLElement>(null);
  const shown = useRef(pathname);

  // A screen reader only notices a new page if the focus moves to it.
  useEffect(() => {
    if (shown.current === pathname) return;
    shown.current = pathname;
    main.current?.focus({ preventScroll: true });
  }, [pathname]);

  return (
    <div className="lg:grid lg:min-h-dvh lg:grid-cols-[15rem_minmax(0,1fr)]">
      <a
        href="#main"
        className="bg-panel text-link sr-only z-50 rounded-md p-3 focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
      >
        Skip to the content
      </a>
      <header className="border-grid bg-panel sticky top-0 z-30 flex items-center gap-2 border-b px-4 py-2 lg:hidden">
        <Sheet
          open={menuOpen}
          onOpenChange={setMenuOpen}
          title="Menu"
          trigger={
            <Button variant="ghost" size="icon" aria-label="Open the menu">
              <ListIcon weight="bold" size={20} aria-hidden />
            </Button>
          }
        >
          <Navigation
            onNavigate={() => {
              setMenuOpen(false);
            }}
          />
        </Sheet>
        <span className="font-semibold">{NAME}</span>
      </header>
      <aside className="border-grid bg-panel hidden border-r p-4 lg:block">
        <div className="sticky top-4">
          <p className="mb-6 px-3 font-semibold">{NAME}</p>
          <Navigation />
        </div>
      </aside>
      <main
        id="main"
        ref={main}
        tabIndex={-1}
        className="mx-auto w-full max-w-6xl px-4 py-6 outline-none sm:px-8"
      >
        <Outlet />
      </main>
      <ScrollRestoration />
    </div>
  );
}
