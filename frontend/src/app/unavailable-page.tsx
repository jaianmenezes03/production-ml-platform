import type { ReactNode } from "react";
import { PageHeader } from "@/components/data/page-header";
import { InTopBar } from "@/components/data/top-bar";
import { UnavailableState } from "@/components/feedback/states";
import { Badge } from "@/components/ui/badge";
import { Panel } from "@/components/ui/panel";
import { Table, TableCell, TableHead, TableRowHead } from "@/components/ui/table";
import { ExternalLink, TextLink } from "@/components/ui/text-link";
import { DESIGN_PROFILE_URL, ROADMAP_URL } from "@/lib/links";
import type { MissingSource } from "./pages";

/** What a page needs before it can show anything. It never has a number. */
export function UnavailablePage({
  title,
  missing,
  children,
}: {
  title: string;
  missing: MissingSource;
  children?: ReactNode;
}) {
  return (
    <>
      <PageHeader title={title} description={`${missing.task}.`} />
      <InTopBar>
        <Badge className="rounded-full px-2.5 py-1">No source yet</Badge>
      </InTopBar>
      <div className="grid gap-4 lg:grid-cols-12">
        <Panel title="Source" className="lg:col-span-8">
          <UnavailableState title="This page has no source yet" phase={missing.phase}>
            <p>{missing.reason}</p>
          </UnavailableState>
        </Panel>
        <Panel title="Prerequisite" className="lg:col-span-4">
          <p>{missing.requirement}</p>
          <ul className="mt-4 space-y-2">
            <li>
              <ExternalLink href={ROADMAP_URL}>Roadmap of the platform</ExternalLink>
            </li>
            <li>
              <ExternalLink href={DESIGN_PROFILE_URL}>
                See the design of this page with made-up data
              </ExternalLink>
            </li>
            <li>
              <TextLink to="/">Results available today</TextLink>
            </li>
          </ul>
        </Panel>
        <div className="min-w-0 lg:col-span-12">
          {children ?? (
            <Panel title="What it will show">
              <Table label="What it will show">
                <thead>
                  <tr>
                    <TableHead>Part</TableHead>
                    <TableHead>Source</TableHead>
                    <TableHead>State</TableHead>
                  </tr>
                </thead>
                <tbody>
                  {missing.planned.map(({ part, source }) => (
                    <tr key={part}>
                      <TableRowHead className="min-w-52">{part}</TableRowHead>
                      <TableCell>{source}</TableCell>
                      <TableCell className="text-ink-secondary whitespace-nowrap">
                        Does not exist yet
                      </TableCell>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </Panel>
          )}
        </div>
      </div>
    </>
  );
}
