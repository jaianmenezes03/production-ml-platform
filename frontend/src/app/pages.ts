import type { Icon } from "@phosphor-icons/react";
import { CubeIcon } from "@phosphor-icons/react/dist/csr/Cube";
import { FlaskIcon } from "@phosphor-icons/react/dist/csr/Flask";
import { GameControllerIcon } from "@phosphor-icons/react/dist/csr/GameController";
import { GaugeIcon } from "@phosphor-icons/react/dist/csr/Gauge";
import { PulseIcon } from "@phosphor-icons/react/dist/csr/Pulse";
import { RocketIcon } from "@phosphor-icons/react/dist/csr/Rocket";
import { SirenIcon } from "@phosphor-icons/react/dist/csr/Siren";

export interface Page {
  path: string;
  title: string;
  icon: Icon;
  /** Only for a page whose source does not exist yet. */
  missing?: { phase: string; reason: string };
}

export const PAGES: Page[] = [
  { path: "/", title: "Overview", icon: GaugeIcon },
  {
    path: "/playground",
    title: "Fraud playground",
    icon: GameControllerIcon,
    missing: {
      phase: "Phase 4",
      reason:
        "It will send a transaction to the model and show the score, the decision and the version that answered. The service that answers does not exist yet.",
    },
  },
  { path: "/registry", title: "Model registry", icon: CubeIcon },
  {
    path: "/monitoring",
    title: "Monitoring",
    icon: PulseIcon,
    missing: {
      phase: "Phase 6",
      reason:
        "It will show drift, late labels and the performance over time. Nothing is monitored yet, because no model is serving.",
    },
  },
  {
    path: "/incidents",
    title: "Incident intelligence",
    icon: SirenIcon,
    missing: {
      phase: "the reliability extension",
      reason:
        "It will follow an incident to its sources. It needs the exercises of Phase 7 and a plan that is not approved yet.",
    },
  },
  {
    path: "/evaluations",
    title: "Evaluation studio",
    icon: FlaskIcon,
    missing: {
      phase: "the reliability extension",
      reason:
        "It will compare evaluations case by case. It needs a plan that is not approved yet, so nothing was evaluated.",
    },
  },
  {
    path: "/deployments",
    title: "Deployments",
    icon: RocketIcon,
    missing: {
      phase: "Phase 5",
      reason:
        "It will show the version that is serving and its releases. No version was deployed, and the champion of the registry is not a deployment.",
    },
  },
];
