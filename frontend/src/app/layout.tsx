import { Menu } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Outlet, ScrollRestoration, useLocation } from "react-router";
import { TopBarSlot } from "@/components/data/top-bar";
import { Button } from "@/components/ui/button";
import { Sheet } from "@/components/ui/sheet";
import { Breadcrumbs } from "./breadcrumbs";
import { CommandPalette } from "./command-palette";
import { Navigation } from "./navigation";

function Brand() {
  return (
    <div className="flex items-center gap-2 px-2.5">
      <span
        aria-hidden
        className="bg-series text-panel flex size-7 shrink-0 items-center justify-center rounded-md text-sm font-semibold"
      >
        F
      </span>
      <span className="font-semibold tracking-tight">
        fraudops<span className="text-series">.</span>
      </span>
    </div>
  );
}

export function Layout() {
  const [menuOpen, setMenuOpen] = useState(false);
  const [slot, setSlot] = useState<HTMLElement | null>(null);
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
    <div className="lg:grid lg:min-h-dvh lg:grid-cols-[15.5rem_minmax(0,1fr)]">
      <a
        href="#main"
        className="bg-panel text-link shadow-raised sr-only z-50 rounded-md p-3 focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
      >
        Skip to the content
      </a>
      <aside className="border-grid bg-panel hidden border-r lg:block">
        <div className="sticky top-0 flex h-dvh flex-col overflow-y-auto px-3 pb-4">
          <div className="mb-4 flex h-14 shrink-0 items-center">
            <Brand />
          </div>
          <p className="border-grid bg-subtle text-ink-secondary mb-4 rounded-lg border px-2.5 py-1.5 text-xs">
            Local workspace
          </p>
          <Navigation />
          <p className="border-grid text-ink-secondary mt-auto border-t px-2.5 pt-3 text-xs">
            Read only. Simulated data.
          </p>
        </div>
      </aside>
      <div className="min-w-0">
        <header className="border-grid bg-panel sticky top-0 z-30 flex min-h-14 items-center gap-3 border-b px-4 sm:px-6">
          <div className="-ml-2 lg:hidden">
            <Sheet
              open={menuOpen}
              onOpenChange={setMenuOpen}
              title="Menu"
              trigger={
                <Button variant="ghost" size="icon" aria-label="Open the menu">
                  <Menu className="size-5" aria-hidden />
                </Button>
              }
            >
              <Navigation
                onNavigate={() => {
                  setMenuOpen(false);
                }}
              />
            </Sheet>
          </div>
          <Breadcrumbs pathname={pathname} />
          <CommandPalette />
          <p className="border-secondary/20 bg-secondary-soft text-secondary hidden rounded-full border px-2.5 py-1 text-[0.6875rem] font-medium tracking-wide uppercase sm:block">
            Sandbox preview
          </p>
          <div ref={setSlot} className="shrink-0" />
        </header>
        <main
          id="main"
          ref={main}
          tabIndex={-1}
          className="mx-auto w-full max-w-[90rem] scroll-mt-14 px-4 py-6 outline-none sm:px-6"
        >
          <TopBarSlot value={slot}>
            <Outlet />
          </TopBarSlot>
        </main>
      </div>
      <ScrollRestoration />
    </div>
  );
}
