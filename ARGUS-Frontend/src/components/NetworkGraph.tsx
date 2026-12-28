import cytoscape, { Core, EdgeSingular, ElementDefinition, NodeSingular } from "cytoscape";
import { useEffect, useRef, useState } from "react";
import type { GraphElements } from "../types";
import { anyOverlap, chooseLayout, labelBox, leavesToCollapse, separate, type Box, type LayoutMode } from "../lib/graphLayout";

// Nova palette — matches CSS design tokens (purple/pink/blue/green)
const TYPE_COLOR: Record<string, string> = {
  person:            "#7c5cfc",   // --purple
  organization:      "#00e676",   // --green
  location:          "#ffd740",   // --amber
  vehicle:           "#90a4ae",   // slate
  financial_account: "#e040fb",   // --pink
  event:             "#ff5252",   // --red
  phone:             "#4fc3f7",   // --blue
  fir:               "#94a3b8",   // light slate
};

const TYPE_SHAPE: Record<string, string> = {
  person:            "ellipse",
  phone:             "round-rectangle",
  fir:               "diamond",
  financial_account: "hexagon",
  organization:      "rectangle",
  location:          "triangle",
  vehicle:           "barrel",
  event:             "star",
};

interface Props {
  elements: GraphElements;
  height?: number;
  onNodeClick?: (id: string) => void;
  onEdgeClick?: (id: string) => void;
  onNodeDoubleClick?: (id: string) => void;
  selectedId?: string | null;
}

export default function NetworkGraph({ elements, height = 460, onNodeClick, onEdgeClick, onNodeDoubleClick, selectedId }: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const cyRef = useRef<Core | null>(null);
  const [tooltip, setTooltip] = useState<{ label: string; type: string; x: number; y: number } | null>(null);
  const [zoom, setZoom] = useState(1);
  // Suspects can link to dozens of FIRs; showing them all buries the real structure,
  // so leaf FIRs are collapsed by default once there are more than FIR_COLLAPSE_AT of them.
  const [expanded, setExpanded] = useState(false);
  const [hiddenCount, setHiddenCount] = useState(0);
  const [choice, setChoice] = useState<"auto" | LayoutMode>("auto");
  const [usedLayout, setUsedLayout] = useState<LayoutMode>("force");
  const runLayoutRef = useRef<((mode: "auto" | LayoutMode) => void) | null>(null);

  useEffect(() => {
    if (!containerRef.current) return;
    const cy = cytoscape({
      container: containerRef.current,
      elements: toCyElements(elements),
      style: [
        {
          selector: "node",
          style: {
            "background-color":   (ele: NodeSingular) => TYPE_COLOR[ele.data("type")] ?? "#64748b",
            "shape":              (ele: NodeSingular) => (TYPE_SHAPE[ele.data("type")] ?? "ellipse") as "ellipse",
            label: (ele: NodeSingular) => {
              const note = String(ele.data("hiddenNote") ?? "");
              return note ? `${ele.data("label")}\n${note}` : String(ele.data("label"));
            },
            color:                "#e2e8f0",
            "font-size":          11,
            "font-weight":        600,
            "text-wrap":          "wrap",
            "text-valign":        "bottom",
            "text-margin-y":      6,
            "text-outline-width": 2.5,
            "text-outline-color": "#0b1120",
            "min-zoomed-font-size": 9,
            width:  (ele: NodeSingular) => nodeSize(ele),
            height: (ele: NodeSingular) => nodeSize(ele),
            "border-width":  1.5,
            "border-color":  "rgba(255,255,255,.35)",
            "background-opacity": 1,
          },
        },
        { selector: "node.hidden", style: { display: "none" } },
        { selector: 'node[type = "fir"]', style: { "font-size": 9, "font-weight": 500, color: "#94a3b8", "min-zoomed-font-size": 10 } },
        {
          selector: "node:selected",
          style: {
            "border-width": 3,
            "border-color": "#7c5cfc",
            "border-opacity": 1,
            "background-opacity": 1,
          },
        },
        {
          selector: "node.dimmed",
          style: {
            "background-opacity": 0.2,
            "text-opacity": 0.2,
          },
        },
        {
          selector: "edge",
          style: {
            width: 1.6,
            "line-color":             "rgba(148,163,255,.5)",
            "line-style":             (ele: EdgeSingular) => (ele.data("direct") ? "solid" : "dashed"),
            "curve-style":            "bezier",
            "target-arrow-shape":     "triangle",
            "target-arrow-color":     "rgba(148,163,255,.7)",
            "arrow-scale":            0.8,
            label:                    "",
            "font-size":              9,
            color:                    "#cbd5e1",
            "text-rotation":          "autorotate",
            "text-outline-width":     1,
            "text-outline-color":     "#080812",
          },
        },
        {
          selector: "edge.highlighted",
          style: {
            "line-color":         "#a5b4fc",
            "target-arrow-color": "#a5b4fc",
            label:                "data(label)",
            width:                3,
            "z-index":            10,
          },
        },
        {
          selector: "edge.dimmed",
          style: {
            opacity: 0.08,
          },
        },
      ],
      minZoom: 0.12,
      maxZoom: 4,
    });

    // Fold leaf nodes (one neighbour) into their hub's badge when there are many, so a hub with dozens of spokes stays readable.
    const liteNodes = cy.nodes().map((n) => ({ id: n.id(), type: String(n.data("type")) }));
    const liteEdges = cy.edges().map((e) => ({ source: String(e.data("source")), target: String(e.data("target")) }));
    const groups = expanded ? new Map<string, string[]>() : leavesToCollapse(liteNodes, liteEdges);
    const allGroups = leavesToCollapse(liteNodes, liteEdges);
    setHiddenCount([...allGroups.values()].reduce((n, l) => n + l.length, 0));
    groups.forEach((leafIds, hubId) => {
      const counts = new Map<string, number>();
      leafIds.forEach((id) => { const t = String(cy.getElementById(id).data("type")); counts.set(t, (counts.get(t) ?? 0) + 1); cy.getElementById(id).addClass("hidden"); });
      cy.getElementById(hubId).data("hiddenNote", [...counts].map(([t, n]) => `+${n} ${t.replace("_", " ")}${n === 1 ? "" : "s"}`).join(", "));
    });

    const visible = () => cy.nodes().not(".hidden") as cytoscape.NodeCollection;
    const settle = () => {
      // Push apart any nodes (with their labels) that still touch, then fit.
      const boxes: Box[] = visible().map((n) => {
        const size = Number(n.height());
        const { w, h } = labelBox(size, String(n.style("label")), 11);
        const p = n.position();
        return { id: n.id(), x: p.x, y: p.y + (h - size) / 2 - 3, w, h };
      });
      const moved = separate(boxes, 8, 120);
      cy.batch(() => boxes.forEach((b) => { const m = moved.get(b.id)!; cy.getElementById(b.id).position({ x: m.x, y: m.y - ((b.h - Number(cy.getElementById(b.id).height())) / 2 - 3) }); }));
      cy.fit(undefined, 40);
      return !anyOverlap(boxes, moved);
    };
    const runLayout = (want: "auto" | LayoutMode) => {
      const vis = visible();
      const links = vis.edgesWith(vis);
      const els = vis.union(links);
      const mode: LayoutMode = want === "auto"
        ? chooseLayout(vis.map((n) => ({ id: n.id(), type: String(n.data("type")) })), links.map((e) => ({ source: String(e.data("source")), target: String(e.data("target")) })))
        : want;
      setUsedLayout(mode);
      const degMax = Math.max(1, ...vis.map((n) => n.degree(false)));
      const hubAt = Math.max(6, degMax * 0.5);
      const concentric = { name: "concentric", animate: false, fit: false, padding: 40, minNodeSpacing: 36, spacingFactor: 1.15, avoidOverlap: true, nodeDimensionsIncludeLabels: true,
        concentric: (n: NodeSingular) => (n.degree(false) >= hubAt ? 2 : 1), levelWidth: () => 0.5 };
      if (mode === "radial") els.layout(concentric as cytoscape.LayoutOptions).run();
      else if (mode === "layered") {
        const root = vis.sort((a, b) => b.degree(false) - a.degree(false)).first();
        els.layout({ name: "breadthfirst", animate: false, fit: false, directed: false, padding: 40, spacingFactor: 1.3, avoidOverlap: true, nodeDimensionsIncludeLabels: true, roots: root.nonempty() ? root : undefined } as cytoscape.LayoutOptions).run();
      } else {
        // start from a deterministic arrangement, then let forces refine it, so the picture is the same every time
        els.layout(concentric as cytoscape.LayoutOptions).run();
        els.layout({ name: "cose", animate: false, fit: false, randomize: false, padding: 40, nodeRepulsion: () => 9000 + vis.length * 500, idealEdgeLength: () => 110, edgeElasticity: () => 80, nodeOverlap: 40, componentSpacing: 100, numIter: 1000, gravity: 0.3 } as cytoscape.LayoutOptions).run();
      }
      settle();
    };
    runLayoutRef.current = runLayout;
    runLayout("auto");

    // Node hover → tooltip
    cy.on("mouseover", "node", (evt) => {
      const node = evt.target as NodeSingular;
      const pos = node.renderedPosition();
      const container = containerRef.current!;
      const rect = container.getBoundingClientRect();
      setTooltip({
        label: node.data("label") as string,
        type:  node.data("type")  as string,
        x:     pos.x + rect.left - container.offsetLeft,
        y:     pos.y + rect.top  - container.offsetTop - 38,
      });
    });
    cy.on("mouseout", "node", () => setTooltip(null));

    // Track zoom
    cy.on("zoom", () => setZoom(cy.zoom()));

    // Click handler — highlight connected edges
    cy.on("tap", "node", (evt) => {
      const node = evt.target as NodeSingular;
      const connected = node.connectedEdges();
      cy.elements().addClass("dimmed");
      node.removeClass("dimmed").addClass("selected");
      connected.removeClass("dimmed").addClass("highlighted");
      connected.connectedNodes().removeClass("dimmed");
      if (onNodeClick) onNodeClick(node.id());
    });
    cy.on("tap", "edge", (evt) => onEdgeClick?.((evt.target as EdgeSingular).id()));

    // Tap on background → reset
    cy.on("tap", (evt) => {
      if (evt.target === cy) {
        cy.elements().removeClass("dimmed highlighted");
      }
    });

    if (onNodeDoubleClick) cy.on("dbltap", "node", (evt) => onNodeDoubleClick((evt.target as NodeSingular).id()));

    cyRef.current = cy;
    return () => {
      setTooltip(null);
      cy.destroy();
      cyRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [elements, expanded]);

  useEffect(() => { runLayoutRef.current?.(choice); }, [choice]);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.nodes().unselect();
    if (selectedId) cy.getElementById(selectedId).select();
  }, [selectedId]);

  return (
    <div style={{ position: "relative", width: "100%", height }}>
      {/* Graph canvas */}
      <div
        ref={containerRef}
        style={{
          width: "100%",
          height: "100%",
          background: "#0b1120",
          borderRadius: "var(--radius-md)",
          border: "1px solid rgba(255,255,255,.06)",
        }}
      />

      {/* Tooltip */}
      {tooltip && (
        <div
          style={{
            position: "absolute",
            left:     tooltip.x,
            top:      tooltip.y,
            transform: "translateX(-50%)",
            pointerEvents: "none",
            background: "#1a1a2e",
            border: "1px solid rgba(124,92,252,.4)",
            borderRadius: 6,
            padding: "5px 10px",
            fontSize: "0.75rem",
            color: "#c8c8d8",
            whiteSpace: "nowrap",
            zIndex: 20,
            boxShadow: "0 4px 16px rgba(0,0,0,.5)",
          }}
        >
          <span style={{ color: TYPE_COLOR[tooltip.type] ?? "#aaa", fontWeight: 700, textTransform: "capitalize" }}>
            {tooltip.type.replace("_", " ")}
          </span>{" · "}
          {tooltip.label}
        </div>
      )}

      {/* Zoom controls */}
      <div style={{ position: "absolute", bottom: 12, right: 12, display: "flex", gap: 4, zIndex: 10 }}>
        {[
          { label: "+", title: "Zoom in",  fn: () => cyRef.current?.zoom({ level: cyRef.current.zoom() * 1.3, renderedPosition: { x: (containerRef.current?.clientWidth ?? 600) / 2, y: (containerRef.current?.clientHeight ?? 400) / 2 } }) },
          { label: "−", title: "Zoom out", fn: () => cyRef.current?.zoom({ level: cyRef.current.zoom() / 1.3, renderedPosition: { x: (containerRef.current?.clientWidth ?? 600) / 2, y: (containerRef.current?.clientHeight ?? 400) / 2 } }) },
          { label: "⊞", title: "Fit all",  fn: () => cyRef.current?.fit(undefined, 32) },
        ].map(({ label, title, fn }) => (
          <button
            key={label}
            title={title}
            type="button"
            onClick={fn}
            style={{
              width: 28, height: 28, borderRadius: 6, border: "1px solid rgba(124,92,252,.3)",
              background: "rgba(10,10,20,.85)", color: "#9988ff", fontSize: 14, display: "flex",
              alignItems: "center", justifyContent: "center", cursor: "pointer", padding: 0,
              backdropFilter: "blur(4px)",
            }}
          >
            {label}
          </button>
        ))}
        <span style={{ fontSize: "0.75rem", color: "#94a3b8", alignSelf: "center", paddingLeft: 4 }}>
          {(zoom * 100).toFixed(0)}%
        </span>
      </div>

      {/* Layout + fold controls */}
      <div style={{ position: "absolute", top: 10, right: 10, zIndex: 10, display: "flex", flexDirection: "column", gap: 6, alignItems: "flex-end" }}>
        <div role="group" aria-label="Graph layout" style={{ display: "flex", gap: 4 }}>
          {(["auto", "radial", "layered", "force"] as const).map((m) => (
            <button key={m} type="button" aria-pressed={choice === m} onClick={() => (choice === m ? runLayoutRef.current?.(m) : setChoice(m))}
              title={m === "auto" ? `Pick the best layout (now: ${usedLayout})` : `${m} layout`}
              style={{ padding: "4px 9px", fontSize: "0.75rem", borderRadius: 6, cursor: "pointer", textTransform: "capitalize",
                border: "1px solid rgba(165,180,252,.4)", background: choice === m ? "rgba(124,92,252,.35)" : "rgba(10,14,28,.9)", color: "#c7d2fe" }}>
              {m}
            </button>
          ))}
          <button type="button" title="Re-spread overlapping nodes" onClick={() => runLayoutRef.current?.(choice)}
            style={{ padding: "4px 9px", fontSize: "0.75rem", borderRadius: 6, cursor: "pointer", border: "1px solid rgba(165,180,252,.4)", background: "rgba(10,14,28,.9)", color: "#c7d2fe" }}>
            Re-spread
          </button>
        </div>
        {hiddenCount > 0 && (
          <button type="button" onClick={() => setExpanded((v) => !v)} aria-pressed={expanded}
            style={{ padding: "5px 11px", fontSize: "0.75rem", borderRadius: 6, border: "1px solid rgba(165,180,252,.4)", background: "rgba(10,14,28,.9)", color: "#c7d2fe", cursor: "pointer" }}>
            {expanded ? `Fold ${hiddenCount} leaf nodes` : `Show ${hiddenCount} folded nodes`}
          </button>
        )}
      </div>

      {/* Legend */}
      <div style={{ position: "absolute", top: 10, left: 10, display: "flex", flexWrap: "wrap", gap: "4px 8px", maxWidth: 260, zIndex: 10, background: "rgba(10,14,28,.7)", padding: "5px 8px", borderRadius: 6 }}>
        {Object.entries(TYPE_COLOR).filter(([t]) => elements.nodes.some(n => n.data.type === t)).map(([type, color]) => (
          <span key={type} style={{ display: "flex", alignItems: "center", gap: 4, fontSize: "0.75rem", color: "#cbd5e1" }}>
            <span style={{ width: 8, height: 8, borderRadius: "50%", background: color, flexShrink: 0, display: "inline-block" }} />
            {type.replace("_", " ")}
          </span>
        ))}
      </div>
    </div>
  );
}

function nodeSize(ele: NodeSingular): number {
  const type = ele.data("type") as string;
  const conf = Number(ele.data("confidence") ?? 0.5);
  if (type === "fir") return 14;
  const base = type === "person" ? 30 : type === "phone" ? 24 : 24;
  // busier nodes are larger, so hubs read as hubs (capped so a hub never swamps its spokes)
  return base + conf * 12 + Math.min(34, Math.sqrt(Number(ele.degree(false))) * 6);
}

function toCyElements(elements: GraphElements): ElementDefinition[] {
  const nodes: ElementDefinition[] = elements.nodes.map((n) => ({ data: { ...n.data } }));
  const edges: ElementDefinition[] = elements.edges.map((e) => ({ data: { ...e.data } }));
  return [...nodes, ...edges];
}
