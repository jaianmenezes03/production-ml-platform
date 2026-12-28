import {
  Activity,
  Boxes,
  ClipboardCheck,
  FlaskConical,
  LayoutDashboard,
  Rocket,
  Siren,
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
    name: "Results",
    pages: [
      { path: "/", title: "Overview", icon: LayoutDashboard },
      { path: "/registry", title: "Model registry", icon: Boxes },
    ],
  },
  {
    name: "Operations",
    pages: [
      {
        path: "/playground",
        title: "Fraud playground",
        icon: FlaskConical,
        missing: {
          phase: "Phase 4",
          tag: "Phase 4",
          requirement: "Serving and Kubernetes",
          reason: "The service that answers a transaction does not exist yet.",
          planned: [
            "A form with the fields that the model needs",
            "The score, the decision and the version that answered",
            "The errors of the service, as it reports them",
          ],
        },
      },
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
    name: "Reliability",
    pages: [
      {
        path: "/incidents",
        title: "Incident intelligence",
        icon: Siren,
        missing: {
          ...RELIABILITY,
          requirement: "Exercises of Phase 7 and an approved plan",
          reason: "No incident was recorded, and the plan of this extension is not approved yet.",
          planned: ["An incident followed to its sources"],
        },
      },
      {
        path: "/evaluations",
        title: "Evaluation studio",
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
];

export const PAGES: Page[] = SECTIONS.flatMap(({ pages }) => pages);

/** The pages inside another one, which are not in the menu. */
const INNER: { pattern: string; title: (id: string) => string }[] = [
  { pattern: "/registry/runs", title: () => "Official runs" },
  { pattern: "/registry/versions/:id", title: (id) => `Version ${id}` },
  { pattern: "/registry/attempts/:id", title: (id) => `Attempt ${shortId(id)}` },
];

export interface Crumb {
  title: string;
  /** Only for a page above the current one. */
  path?: string;
}

export function breadcrumbs(pathname: string): Crumb[] {
  for (const { name, pages } of SECTIONS) {
    for (const { path, title } of pages) {
      if (matchPath(path, pathname)) return [{ title: name }, { title }];
      for (const inner of INNER) {
        const match = inner.pattern.startsWith(`${path}/`) && matchPath(inner.pattern, pathname);
        if (match) {
          return [
            { title: name },
            { title, path },
            { title: inner.title(match.params["id"] ?? "") },
          ];
        }
      }
    }
  }
  return [{ title: "Page not found" }];
}
