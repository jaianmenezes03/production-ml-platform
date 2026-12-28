import { ExternalLink } from "@/components/ui/text-link";
import { commitUrl } from "@/lib/links";
import { shortId } from "@/lib/format";

export function Code({ children }: { children: string }) {
  return <code className="font-mono text-[0.92em] font-normal break-all">{children}</code>;
}

export function CommitLink({ commit, full = false }: { commit: string; full?: boolean }) {
  return (
    <ExternalLink href={commitUrl(commit)}>
      <Code>{full ? commit : shortId(commit)}</Code>
    </ExternalLink>
  );
}

export function Checksums({ checksums }: { checksums: Record<string, string> }) {
  return (
    <ul className="space-y-2">
      {Object.entries(checksums).map(([file, checksum]) => (
        <li key={file}>
          <span className="text-ink-secondary block text-xs">{file}</span>
          <Code>{checksum}</Code>
        </li>
      ))}
    </ul>
  );
}
