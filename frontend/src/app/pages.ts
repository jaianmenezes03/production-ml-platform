import {
  Activity,
  ClipboardCheck,
  FlaskConical,
  Layers,
  LayoutDashboard,
  ListChecks,
  Rocket,
  Workflow,
  Zap,
  type LucideIcon,
} from "lucide-react";
import { matchPath } from "react-router";
import { shortId } from "@/lib/format";

export interface MissingSource {
  /** Completes "arrives with". */
  phase: string;
  /** For the menu, where there is little room. */
  tag: string;
  requirement: string;
  reason: string;
  planned: string[];
}

export interface Page {
  path: string;
  title: string;
  icon: LucideIcon;
  /** Other addresses that open the same page. */
  aliases?: string[];
  /** Only for a page whose source does not exist yet. */
  missing?: MissingSource;
}

export interface Section {
  name: string;
  pages: Page[];
}

const RELIABILITY = {
  phase: "the reliability extension",
  tag: "Proposed",
};

export const SECTIONS: Section[] = [
  {
    name: "Operations",
    pages: [
      { path: "/", title: "Overview", icon: LayoutDashboard },
      { path: "/playground", title: "Fraud Playground", icon: FlaskConical },
      {
        path: "/reviews",
        title: "Review Queue",
        icon: ListChecks,
        missing: {
          phase: "an approved review contract",
          tag: "Pending",
          requirement: "Authorized queue, review mutation, audit and confirmed labels",
          reason:
            "No review service exists, so the console cannot list cases or record a human decision.",
          planned: [
            "A server-provided queue with stable case ids",
            "A reasoned approve or decline, confirmed by the server",
            "Audit history kept apart from confirmed ground truth",
          ],
        },
      },
    ],
  },
  {
    name: "Machine Learning",
    pages: [
      {
        path: "/models",
        title: "Model Registry",
        icon: Layers,
        aliases: ["/registry"],
      },
      {
        path: "/inference",
        title: "Inference Lab",
        icon: Zap,
        missing: {
          phase: "Phase 4, task 5",
          tag: "Phase 4",
          requirement: "Measured runtime benchmarks",
          reason: "No benchmark file exists, so latency, throughput and memory stay unmeasured.",
          planned: [
            "Latency and throughput of recorded runs",
            "Native, optimized and ONNX results where they were measured",
            "Decision parity, which can block a faster candidate",
          ],
        },
      },
      {
        path: "/monitoring",
        title: "Monitoring",
        icon: Activity,
        missing: {
          phase: "Phase 6",
          tag: "Phase 6",
          requirement: "Monitoring and retraining",
          reason: "Nothing is monitored yet, because no model is serving.",
          planned: [
            "Drift between periods",
            "Labels that arrive late",
            "The performance over time",
          ],
        },
      },
    ],
  },
  {
    name: "AI Reliability",
    pages: [
      {
        path: "/incidents",
        title: "Incidents",
        icon: Workflow,
        missing: {
          ...RELIABILITY,
          requirement: "Exercises of Phase 7 and an approved plan",
          reason: "No incident was recorded, and the plan of this extension is not approved yet.",
          planned: ["An incident followed to its sources"],
        },
      },
      {
        path: "/evaluations",
        title: "Evaluation Studio",
        icon: ClipboardCheck,
        missing: {
          ...RELIABILITY,
          requirement: "An approved plan",
          reason: "The plan of this extension is not approved yet, so nothing was evaluated.",
          planned: [
            "Evaluations compared case by case",
            "What passed, failed, needs review or was not evaluated",
          ],
        },
      },
    ],
  },
  {
    name: "Infrastructure",
    pages: [
      {
        path: "/deployments",
        title: "Deployments",
        icon: Rocket,
        missing: {
          phase: "Phase 5",
          tag: "Phase 5",
          requirement: "Deployment automation",
          reason: "No version was deployed, and the champion of the registry is not a deployment.",
          planned: ["The version that is serving", "Its releases and rollbacks"],
        },
      },
    ],
  },
];

export const PAGES: Page[] = SECTIONS.flatMap(({ pages }) => pages);

/** The pages inside another one, which are not in the menu. */
const INNER: { pattern: string; title: (id: string) => string }[] = [
  { pattern: "/registry/runs", title: () => "Official runs" },
  { pattern: "/models/runs", title: () => "Official runs" },
  { pattern: "/registry/benchmarks", title: () => "Inference benchmarks" },
  { pattern: "/registry/versions/:id", title: (id) => `Version ${id}` },
  { pattern: "/models/versions/:id", title: (id) => `Version ${id}` },
  { pattern: "/registry/attempts/:id", title: (id) => `Attempt ${shortId(id)}` },
  { pattern: "/models/attempts/:id", title: (id) => `Attempt ${shortId(id)}` },
  { pattern: "/reviews/:id", title: (id) => `Case ${id}` },
  { pattern: "/inference/:id", title: (id) => `Benchmark ${shortId(id)}` },
  { pattern: "/incidents/:id", title: (id) => `Incident ${id}` },
  { pattern: "/evaluations/:id", title: (id) => `Run ${shortId(id)}` },
  { pattern: "/deployments/:id", title: (id) => `Release ${id}` },
];

export interface Crumb {
  title: string;
  /** Only for a page above the current one. */
  path?: string;
}

export function breadcrumbs(pathname: string): Crumb[] {
  for (const { name, pages } of SECTIONS) {
    for (const page of pages) {
      if (matchPath({ path: page.path, end: true }, pathname)) {
        return [{ title: name }, { title: page.title }];
      }
      if ((page.aliases ?? []).some((alias) => matchPath({ path: alias, end: true }, pathname))) {
        return [{ title: name }, { title: page.title }];
      }
      for (const inner of INNER) {
        const underPage =
          inner.pattern === page.path ||
          inner.pattern.startsWith(`${page.path}/`) ||
          (page.aliases ?? []).some(
            (alias) => inner.pattern === alias || inner.pattern.startsWith(`${alias}/`),
          );
        const match = underPage ? matchPath(inner.pattern, pathname) : null;
        if (match) {
          const parent =
            (page.aliases ?? []).find(
              (alias) => pathname === alias || pathname.startsWith(`${alias}/`),
            ) ?? page.path;
          return [
            { title: name },
            { title: page.title, path: parent },
            { title: inner.title(match.params["id"] ?? "") },
          ];
        }
      }
    }
  }
  return [{ title: "Page not found" }];
}
