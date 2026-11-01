// Layout decisions for the network graph, kept free of Cytoscape so they can be tested: which layout suits a graph's shape,
// which leaf nodes to fold into their hub, and a pass that pushes apart nodes (and their labels) that still touch.

export type LayoutMode = "radial" | "layered" | "force";

export interface LiteNode { id: string; type: string }
export interface LiteEdge { source: string; target: string }

/** FIR leaf nodes (one neighbour) are folded into their hub once a graph has more than this many of them. */
export const COLLAPSE_AT = 12;
export const OTHER_COLLAPSE_AT = 60;

export function degrees(nodes: LiteNode[], edges: LiteEdge[]): Map<string, number> {
  const d = new Map(nodes.map((n) => [n.id, 0]));
  for (const e of edges) {
    if (e.source === e.target) continue;
    if (d.has(e.source)) d.set(e.source, (d.get(e.source) ?? 0) + 1);
    if (d.has(e.target)) d.set(e.target, (d.get(e.target) ?? 0) + 1);
  }
  return d;
}

/** radial: one hub with many spokes; force also handles several hubs (mule-style fan-in/fan-out, each hub with its own fan); layered: tree-like with real depth; force: everything else. */
export function chooseLayout(nodes: LiteNode[], edges: LiteEdge[]): LayoutMode {
  const n = nodes.length;
  if (n < 6) return "force";
  const deg = [...degrees(nodes, edges).values()].sort((a, b) => b - a);
  const hubs = deg.filter((x) => x >= Math.max(6, n * 0.25)).length;
  const spokeShare = deg.filter((x) => x <= 2).length / n;
  if (hubs === 1 && spokeShare >= 0.6 && n <= 30) return "radial"; // one hub: spokes in a ring (a ring of more than ~30 gets too wide to read)
  if (hubs >= 1 && hubs <= 4 && spokeShare >= 0.6) return "force"; // several hubs, or one big one: forces give each hub its own fan of spokes
  const treeLike = edges.length <= n * 1.15;
  if (treeLike && deg[0] <= Math.max(5, n * 0.2)) return "layered";
  return "force";
}

/** FIR leaves are folded once there are more than `firLimit` of them; other leaf nodes only when there are more than `otherLimit`
 *  (spokes are often the point, e.g. the accounts feeding a mule hub). Leaves fold into the one neighbour they hang from. */
export function leavesToCollapse(nodes: LiteNode[], edges: LiteEdge[], firLimit = COLLAPSE_AT, otherLimit = OTHER_COLLAPSE_AT): Map<string, string[]> {
  const deg = degrees(nodes, edges);
  const type = new Map(nodes.map((n) => [n.id, n.type]));
  const neighbour = new Map<string, string>();
  for (const e of edges) {
    if (e.source === e.target) continue;
    if (deg.get(e.source) === 1) neighbour.set(e.source, e.target);
    if (deg.get(e.target) === 1) neighbour.set(e.target, e.source);
  }
  const all = [...neighbour.keys()];
  const firs = all.filter((l) => type.get(l) === "fir");
  const others = all.filter((l) => type.get(l) !== "fir");
  const leaves = [...(firs.length > firLimit ? firs : []), ...(others.length > otherLimit ? others : [])];
  const groups = new Map<string, string[]>();
  for (const leaf of leaves) {
    const hub = neighbour.get(leaf)!;
    if (deg.get(hub) === 1) continue; // two nodes joined only to each other: keep both
    groups.set(hub, [...(groups.get(hub) ?? []), leaf]);
  }
  return groups;
}

export interface Box { id: string; x: number; y: number; w: number; h: number }

/** Move overlapping boxes apart (each pair shares the correction) until none touch or the pass budget runs out. Returns new positions. */
export function separate(boxes: Box[], gap = 6, passes = 60): Map<string, { x: number; y: number }> {
  const pos = new Map(boxes.map((b) => [b.id, { x: b.x, y: b.y }]));
  for (let pass = 0; pass < passes; pass++) {
    let moved = false;
    for (let i = 0; i < boxes.length; i++) {
      for (let j = i + 1; j < boxes.length; j++) {
        const a = boxes[i], b = boxes[j];
        const pa = pos.get(a.id)!, pb = pos.get(b.id)!;
        const dx = pb.x - pa.x, dy = pb.y - pa.y;
        const ox = (a.w + b.w) / 2 + gap - Math.abs(dx);
        const oy = (a.h + b.h) / 2 + gap - Math.abs(dy);
        if (ox <= 0 || oy <= 0) continue;
        moved = true;
        // push along the axis that needs the smaller move; identical positions are split deterministically by order
        if (ox < oy) { const s = (dx === 0 ? (i % 2 ? 1 : -1) : Math.sign(dx)) * ox / 2; pa.x -= s; pb.x += s; }
        else { const s = (dy === 0 ? (j % 2 ? 1 : -1) : Math.sign(dy)) * oy / 2; pa.y -= s; pb.y += s; }
      }
    }
    if (!moved) break;
  }
  return pos;
}

/** True when any two boxes still overlap (used by tests and as a cheap final check). */
export function anyOverlap(boxes: Box[], pos: Map<string, { x: number; y: number }>, gap = 0): boolean {
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
    const a = boxes[i], b = boxes[j], pa = pos.get(a.id)!, pb = pos.get(b.id)!;
    if ((a.w + b.w) / 2 + gap - Math.abs(pb.x - pa.x) > 0.001 && (a.h + b.h) / 2 + gap - Math.abs(pb.y - pa.y) > 0.001) return true;
  }
  return false;
}

/** Rough label box under a node: width from the text length at the label's font size. */
export function labelBox(size: number, label: string, fontSize = 11): { w: number; h: number } {
  const lines = String(label).split("\n");
  const w = Math.max(size, ...lines.map((l) => l.length * fontSize * 0.58));
  return { w, h: size + 6 + lines.length * (fontSize + 3) };
}
