import { ClockCountdownIcon } from "@phosphor-icons/react/dist/csr/ClockCountdown";
import { PlugsIcon } from "@phosphor-icons/react/dist/csr/Plugs";
import { TrayIcon } from "@phosphor-icons/react/dist/csr/Tray";
import { WarningCircleIcon } from "@phosphor-icons/react/dist/csr/WarningCircle";
import type { ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

export function LoadingState({ label }: { label: string }) {
  return (
    <div role="status" className="space-y-4">
      <span className="sr-only">{label}</span>
      {["h-8 w-1/3", "h-28", "h-64"].map((size) => (
        <div
          key={size}
          aria-hidden
          className={`bg-grid rounded-lg motion-safe:animate-pulse ${size}`}
        />
      ))}
    </div>
  );
}

function Message({
  icon,
  title,
  children,
}: {
  icon: ReactNode;
  title: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="flex gap-3">
      <span className="mt-0.5 shrink-0 text-xl">{icon}</span>
      <div className="min-w-0 space-y-2">
        <p className="font-medium">{title}</p>
        <div className="text-ink-secondary max-w-prose space-y-3">{children}</div>
      </div>
    </div>
  );
}

/** The source answered, and it has nothing. */
export function EmptyState({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Message icon={<TrayIcon weight="duotone" aria-hidden />} title={title}>
      {children}
    </Message>
  );
}

/** The source does not exist yet. */
export function UnavailableState({
  title,
  phase,
  children,
}: {
  title: string;
  phase: string;
  children: ReactNode;
}) {
  return (
    <Message
      icon={<PlugsIcon weight="duotone" aria-hidden />}
      title={
        <span className="flex flex-wrap items-center gap-2">
          {title}
          {/* The phase can be long, so this one may take two lines on a phone. */}
          <Badge className="rounded-xl whitespace-normal">
            Not available, arrives with {phase}
          </Badge>
        </span>
      }
    >
      {children}
    </Message>
  );
}

export function ErrorState({
  title,
  message,
  onRetry,
  retrying = false,
}: {
  title: string;
  message: string;
  onRetry?: () => void;
  retrying?: boolean;
}) {
  return (
    <div role="alert" className="border-blocked bg-panel rounded-lg border p-4 sm:p-5">
      <Message
        icon={<WarningCircleIcon weight="duotone" className="text-blocked" aria-hidden />}
        title={title}
      >
        <p>{message}</p>
        {onRetry && (
          <Button onClick={onRetry} disabled={retrying} className="text-ink">
            {retrying ? "Trying again" : "Try again"}
          </Button>
        )}
      </Message>
    </div>
  );
}

/** What is on the page was loaded before, and the last try to refresh it failed. */
export function StaleNotice({ loadedAt, message }: { loadedAt: string; message: string }) {
  return (
    <div role="alert" className="border-attention bg-panel mb-6 rounded-lg border p-4">
      <Message
        icon={<ClockCountdownIcon weight="duotone" className="text-attention" aria-hidden />}
        title="This page may be out of date"
      >
        <p>
          {message} You are seeing the copy loaded at {loadedAt}.
        </p>
      </Message>
    </div>
  );
}
