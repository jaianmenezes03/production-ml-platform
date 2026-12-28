import type { ReactNode } from "react";
import { PageHeader } from "@/components/data/page-header";
import { InTopBar } from "@/components/data/top-bar";
import { UnavailableState } from "@/components/feedback/states";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/panel";
import { ExternalLink, TextLink } from "@/components/ui/text-link";
import { ROADMAP_URL } from "@/lib/links";
import type { MissingSource } from "./pages";

export function UnavailableWorkspace({
  title,
  description,
  missing,
  children,
}: {
  title: string;
  description: string;
  missing: MissingSource;
  children: ReactNode;
}) {
  return (
    <>
      <PageHeader title={title} description={description} />
      <InTopBar>
        <Badge className="rounded-full px-2.5 py-1">No source yet</Badge>
      </InTopBar>
      <div className="space-y-4">
        <Card className="grid gap-6 p-0 sm:p-0 lg:grid-cols-[minmax(0,1fr)_20rem] lg:gap-0">
          <div className="p-4 pb-0 sm:p-6 sm:pb-0 lg:pb-6">
            <UnavailableState title="This page has no source yet" phase={missing.phase}>
              <p>{missing.reason}</p>
            </UnavailableState>
            <h2 className="mt-6 mb-3 font-medium sm:ml-11">What it will show</h2>
            <ul className="text-ink-secondary marker:text-control list-disc space-y-1.5 pl-4 sm:ml-11">
              {missing.planned.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </div>
          <div className="border-grid bg-page space-y-4 rounded-b-xl border-t p-4 sm:p-6 lg:rounded-r-xl lg:rounded-bl-none lg:border-t-0 lg:border-l">
            <div>
              <h2 className="text-ink-secondary text-xs">Prerequisite</h2>
              <p className="mt-1 text-lg font-semibold tracking-tight first-letter:uppercase">
                {missing.phase}
              </p>
              <p className="text-ink-secondary">{missing.requirement}</p>
            </div>
            <ul className="space-y-2">
              <li>
                <ExternalLink href={ROADMAP_URL}>Roadmap of the platform</ExternalLink>
              </li>
              <li>
                <TextLink to="/">Results available today</TextLink>
              </li>
            </ul>
          </div>
        </Card>
        {children}
      </div>
    </>
  );
}
