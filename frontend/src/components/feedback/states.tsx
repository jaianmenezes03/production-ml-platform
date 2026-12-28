import { CircleAlert, Clock, Inbox, Unplug } from "lucide-react";
import type { ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/cn";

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

const TONES = {
  neutral: "border-grid bg-subtle text-ink-secondary",
  blocked: "border-blocked/25 bg-blocked-soft text-blocked",
  attention: "border-attention/25 bg-attention-soft text-attention",
};

export function Message({
  icon,
  tone = "neutral",
  title,
  children,
}: {
  icon: ReactNode;
  tone?: keyof typeof TONES;
  title: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="flex gap-3">
      <span
        className={cn(
          "flex size-8 shrink-0 items-center justify-center rounded-md border [&>svg]:size-4",
          TONES[tone],
        )}
      >
        {icon}
      </span>
      <div className="min-w-0 space-y-1.5 pt-1.5">
        <div className="font-medium">{title}</div>
        <div className="text-ink-secondary max-w-prose space-y-3">{children}</div>
      </div>
    </div>
  );
}

/** The source answered, and it has nothing. */
export function EmptyState({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Message icon={<Inbox aria-hidden />} title={title}>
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
      icon={<Unplug aria-hidden />}
      title={
        <span className="flex flex-wrap items-center gap-2">
          {title}
          {/* The phase can be long, so this one may take two lines on a phone. */}
          <Badge className="whitespace-normal">Not available, arrives with {phase}</Badge>
        </span>
      }
    >
      {children}
    </Message>
  );
}

/** It takes the place of a whole page, so its title is the one of the page. */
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
    <div
      role="alert"
      className="border-blocked/40 bg-panel shadow-card rounded-lg border p-4 sm:p-5"
    >
      <Message icon={<CircleAlert aria-hidden />} tone="blocked" title={<h1>{title}</h1>}>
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
    <div
      role="alert"
      className="border-attention/40 bg-panel shadow-card mb-5 rounded-lg border p-4"
    >
      <Message icon={<Clock aria-hidden />} tone="attention" title="This page may be out of date">
        <p>
          {message} You are seeing the copy loaded at {loadedAt}.
        </p>
      </Message>
    </div>
  );
}
