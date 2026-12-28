import {
  Background,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  useViewport,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/base.css";
import {
  Bell,
  BookOpen,
  ChartNoAxesColumn,
  Layers,
  Maximize,
  Minus,
  Plus,
  Scale,
  Sparkles,
  type LucideIcon,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/cn";
import { STATES, type Step, type StepKind } from "./investigation";

const WIDTH = 136;
const HEIGHT = 76;

const ICONS: Record<StepKind, LucideIcon> = {
  signal: Bell,
  analysis: ChartNoAxesColumn,
  retrieval: Layers,
  reasoning: Sparkles,
  evaluation: Scale,
};

type StepNode = Node<{ step: Step; chosen: boolean; onSelect: (id: string) => void }, "step">;

/** A real button, so that the keyboard chooses a step as it chooses anything else on the page. */
function StepCard({ data: { step, chosen, onSelect } }: NodeProps<StepNode>) {
  const Icon = step.id === "step-runbook" ? BookOpen : ICONS[step.kind];
  const { label } = STATES[step.state];
  return (
    <>
      <Handle type="target" position={Position.Left} className="invisible" isConnectable={false} />
      <button
        type="button"
        aria-pressed={chosen}
        style={{ width: WIDTH, minHeight: HEIGHT }}
        className={cn(
          "nodrag nopan bg-panel shadow-card flex cursor-pointer items-start gap-2 rounded-xl border px-2.5 py-2.5 text-left",
          step.state === "completed" && "border-grid",
          step.state === "needs_review" && "border-rose/40 bg-rose-soft",
          step.state === "failed" && "border-blocked/50 bg-blocked-soft",
          step.state === "not_recorded" && "border-control border-dashed",
          chosen && "border-link ring-link ring-1",
        )}
        onClick={() => {
          onSelect(step.id);
        }}
      >
        <Icon className="text-link mt-0.5 size-4 shrink-0" aria-hidden />
        <span className="min-w-0 text-xs">
          <span className="block text-[0.8125rem] font-semibold">{step.name}</span>
          <span className="text-ink-secondary block">{step.detail}</span>
          <span className={step.state === "completed" ? "sr-only" : "mt-0.5 block font-medium"}>
            {label}
          </span>
        </span>
      </button>
      <Handle type="source" position={Position.Right} className="invisible" isConnectable={false} />
    </>
  );
}

const nodeTypes = { step: StepCard };

function Controls() {
  const { zoomIn, zoomOut, fitView } = useReactFlow();
  const { zoom } = useViewport();
  return (
    <div role="group" aria-label="View of the graph" className="flex items-center gap-1">
      <Button variant="ghost" size="icon" aria-label="Zoom out" onClick={() => void zoomOut()}>
        <Minus className="size-4" aria-hidden />
      </Button>
      <output className="w-11 text-center text-xs tabular-nums">{Math.round(zoom * 100)}%</output>
      <Button variant="ghost" size="icon" aria-label="Zoom in" onClick={() => void zoomIn()}>
        <Plus className="size-4" aria-hidden />
      </Button>
      <Button
        variant="ghost"
        size="icon"
        aria-label="Show the whole graph"
        onClick={() => void fitView({ padding: 0.08 })}
      >
        <Maximize className="size-4" aria-hidden />
      </Button>
    </div>
  );
}

/** The recorded order of the steps. An arrow says that a result was used, and not a cause. */
export default function IncidentGraph({
  steps,
  selected,
  onSelect,
}: {
  steps: Step[];
  selected: string;
  onSelect: (id: string) => void;
}) {
  const nodes = steps.map((step): StepNode => ({
    id: step.id,
    type: "step",
    position: step.position,
    initialWidth: WIDTH,
    initialHeight: HEIGHT,
    focusable: false,
    data: { step, chosen: step.id === selected, onSelect },
  }));
  const edges = steps.flatMap(({ id, after }) =>
    after.map((source): Edge => ({
      id: `${source}-${id}`,
      source,
      target: id,
      focusable: false,
      style: { stroke: "var(--color-ink-secondary)", strokeWidth: 1.5 },
      markerEnd: { type: MarkerType.ArrowClosed, color: "var(--color-ink-secondary)" },
    })),
  );
  return (
    <ReactFlowProvider>
      <div className="mb-2 flex justify-end">
        <Controls />
      </div>
      <div className="border-grid h-88 overflow-hidden rounded-lg border">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          nodesDraggable={false}
          nodesConnectable={false}
          elementsSelectable={false}
          // The wheel moves the page, and the buttons change the zoom.
          zoomOnScroll={false}
          preventScrolling={false}
          minZoom={0.25}
          maxZoom={1.75}
          fitView
          fitViewOptions={{ padding: 0.08 }}
          aria-label="Steps of the investigation"
        >
          <Background color="var(--color-control)" gap={18} size={1} />
        </ReactFlow>
      </div>
    </ReactFlowProvider>
  );
}
