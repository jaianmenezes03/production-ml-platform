import {
  Activity,
  ChartNoAxesColumn,
  FlaskConical,
  Layers,
  ListChecks,
  Rocket,
  SquareCheckBig,
  TriangleAlert,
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
  /** The question that the page answers, and the parts that answer it. */
  task: string;
  planned: { part: string; source: string }[];
}

export interface Page {
  path: string;
  /** In the menu. */
  title: string;
  /** At the top of the page. */
  heading: string;
  icon: LucideIcon;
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
      { path: "/", title: "Overview", heading: "Risk intelligence", icon: ChartNoAxesColumn },
      {
        path: "/playground",
        title: "Fraud Playground",
        heading: "Fraud playground",
        icon: FlaskConical,
      },
      {
        path: "/reviews",
        title: "Review Queue",
        heading: "Review queue",
        icon: ListChecks,
        missing: {
          phase: "an approved review service",
          tag: "Proposed",
          requirement: "A queue, permissions, an audit history and the life of a confirmed label",
          reason:
            "The API decides which transactions need a review, and nothing keeps them for a person yet.",
          task: "Review a suspicious transaction and record why",
          planned: [
            { part: "Transactions that wait, by risk and time", source: "Review service" },
            { part: "The decision of the model, apart from the one of the person", source: "API" },
            { part: "Who decided, when and why", source: "Audit history" },
          ],
        },
      },
    ],
  },
  {
    name: "Machine Learning",
    pages: [
      { path: "/models", title: "Model Registry", heading: "Model registry", icon: Layers },
      {
        path: "/inference",
        title: "Inference Lab",
        heading: "Inference lab",
        icon: Zap,
        missing: {
          phase: "Phase 4, task 5",
          tag: "Phase 4",
          requirement: "Files written by the benchmarks",
          reason:
            "The time, the throughput and the use of CPU and memory come from files that the benchmarks write. None of them is recorded yet, so no number is shown.",
          task: "Compare runtimes without giving up equal decisions",
          planned: [],
        },
      },
      {
        path: "/monitoring",
        title: "Monitoring",
        heading: "Model monitoring",
        icon: Activity,
        missing: {
          phase: "Phase 6",
          tag: "Phase 6",
          requirement: "Monitoring and retraining",
          reason: "Nothing is monitored yet, because no model answers real traffic.",
          task: "See if the data changed, and if the performance is known",
          planned: [
            { part: "Each feature against its reference", source: "Drift report" },
            { part: "The drift over time, with its limit", source: "Drift report" },
            { part: "How many labels are confirmed", source: "Delayed labels" },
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
        heading: "Incidents",
        icon: TriangleAlert,
        missing: {
          ...RELIABILITY,
          requirement: "Exercises of Phase 7 and an approved plan",
          reason: "No incident was recorded, and the plan of this extension is not approved yet.",
          task: "Follow an investigation back to its evidence",
          planned: [
            { part: "The steps that ran, and what each one used", source: "Execution events" },
            { part: "When each step started and ended", source: "Trace" },
            { part: "The sources behind a hypothesis", source: "Retrieval results" },
          ],
        },
      },
      {
        path: "/evaluations",
        title: "Evaluation Studio",
        heading: "Evaluation studio",
        icon: SquareCheckBig,
        missing: {
          ...RELIABILITY,
          requirement: "An approved plan",
          reason: "The plan of this extension is not approved yet, so nothing was evaluated.",
          task: "Compare judges, and open the cases where they disagree",
          planned: [
            { part: "Agreement, cost and time of each judge", source: "Evaluation runs" },
            { part: "Each criterion, judge by judge", source: "Evaluation runs" },
            { part: "The answer, the evidence and the rubric of a case", source: "Dataset" },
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
        heading: "Deployment & reliability",
        icon: Rocket,
        missing: {
          phase: "Phase 5",
          tag: "Phase 5",
          requirement: "Deployment automation",
          reason: "No release was recorded, and the champion of the registry is not a deployment.",
          task: "Rebuild how a release went, and confirm a rollback",
          planned: [
            { part: "The version that is serving, and since when", source: "Cluster state" },
            { part: "The time and the errors of a new version", source: "Telemetry" },
            { part: "The gates and the events of a release", source: "Release pipeline" },
          ],
        },
      },
    ],
  },
];

export const PAGES: Page[] = SECTIONS.flatMap(({ pages }) => pages);

/** The pages inside another one, which are not in the menu. */
const INNER: { parent: string; pattern: string; title: (id: string) => string }[] = [
  { parent: "/", pattern: "/results", title: () => "Final results" },
  { parent: "/models", pattern: "/models/versions", title: () => "Versions" },
  { parent: "/models", pattern: "/models/promotion", title: () => "Promotion evidence" },
  { parent: "/models", pattern: "/models/runs", title: () => "Official runs" },
  { parent: "/models", pattern: "/models/versions/:id", title: (id) => `Version ${id}` },
  { parent: "/models", pattern: "/models/attempts/:id", title: (id) => `Attempt ${shortId(id)}` },
  { parent: "/reviews", pattern: "/reviews/:id", title: (id) => id },
  { parent: "/incidents", pattern: "/incidents/:id", title: (id) => id },
];

export interface Crumb {
  title: string;
  /** Only for a page above the current one. */
  path?: string;
}

/** Only an inner page has one, because the menu already says where the others are. */
export function breadcrumbs(pathname: string): Crumb[] {
  for (const { parent, pattern, title } of INNER) {
    const match = matchPath(pattern, pathname);
    const above = PAGES.find(({ path }) => path === parent);
    if (match && above) {
      return [{ title: above.title, path: parent }, { title: title(match.params["id"] ?? "") }];
    }
  }
  return [];
}
