// Checks for src/lib/graphLayout.ts: layout choice by graph shape, folding of leaf nodes, and overlap separation.
import assert from "node:assert/strict";
import { test } from "node:test";
import { loadTs } from "./load-ts.mjs";

const G = await loadTs("graphLayout");
const mk = (n, type = "person") => Array.from({ length: n }, (_, i) => ({ id: `n${i}`, type }));

function hubAndSpokes(spokes, hubs = 1) {
  const nodes = [...Array.from({ length: hubs }, (_, i) => ({ id: `h${i}`, type: "financial_account" })), ...Array.from({ length: spokes }, (_, i) => ({ id: `s${i}`, type: "financial_account" }))];
  const edges = Array.from({ length: spokes }, (_, i) => ({ source: `s${i}`, target: `h${i % hubs}` }));
  return { nodes, edges };
}

test("one hub with many spokes gets the radial layout; several hubs get force so each keeps its own fan", () => {
  const one = hubAndSpokes(20, 1);
  assert.equal(G.chooseLayout(one.nodes, one.edges), "radial");
  const bigOne = hubAndSpokes(40, 1);
  assert.equal(G.chooseLayout(bigOne.nodes, bigOne.edges), "force");
  const two = hubAndSpokes(30, 2);
  assert.equal(G.chooseLayout(two.nodes, two.edges), "force");
});

test("tiny graphs use force; a chain-like tree uses layered; a dense mesh uses force", () => {
  assert.equal(G.chooseLayout(mk(4), [{ source: "n0", target: "n1" }]), "force");
  const tree = mk(12); const te = tree.slice(1).map((n, i) => ({ source: `n${Math.floor(i / 2)}`, target: n.id }));
  assert.equal(G.chooseLayout(tree, te), "layered");
  const mesh = mk(10); const me = []; for (let i = 0; i < 10; i++) for (let j = i + 1; j < 10; j++) me.push({ source: `n${i}`, target: `n${j}` });
  assert.equal(G.chooseLayout(mesh, me), "force");
});

test("account/phone spokes stay visible until there are very many; FIR leaves fold sooner", () => {
  const mule = hubAndSpokes(30);
  assert.equal(G.leavesToCollapse(mule.nodes, mule.edges).size, 0);
  const huge = hubAndSpokes(80);
  const groups = G.leavesToCollapse(huge.nodes, huge.edges);
  assert.equal(groups.size, 1); assert.equal(groups.get("h0").length, 80);
  const firs = { nodes: [{ id: "h", type: "person" }, ...Array.from({ length: 20 }, (_, i) => ({ id: `f${i}`, type: "fir" }))], edges: Array.from({ length: 20 }, (_, i) => ({ source: `f${i}`, target: "h" })) };
  assert.equal(G.leavesToCollapse(firs.nodes, firs.edges).get("h").length, 20);
  const fewFirs = { nodes: firs.nodes.slice(0, 9), edges: firs.edges.slice(0, 8) };
  assert.equal(G.leavesToCollapse(fewFirs.nodes, fewFirs.edges).size, 0);
});

test("two nodes joined only to each other are never folded away", () => {
  const nodes = [...mk(80, "fir"), { id: "hub", type: "person" }, { id: "a", type: "phone" }, { id: "b", type: "phone" }];
  const edges = [...mk(80, "fir").map((n) => ({ source: n.id, target: "hub" })), { source: "a", target: "b" }];
  const groups = G.leavesToCollapse(nodes, edges);
  assert.ok(![...groups.values()].flat().includes("a") && ![...groups.values()].flat().includes("b"));
});

test("separate() removes overlap, including nodes stacked on the same point", () => {
  const boxes = Array.from({ length: 25 }, (_, i) => ({ id: `n${i}`, x: 100 + (i % 3), y: 100 + (i % 2), w: 40, h: 60 }));
  assert.ok(G.anyOverlap(boxes, new Map(boxes.map((b) => [b.id, { x: b.x, y: b.y }]))));
  const pos = G.separate(boxes, 6, 200);
  assert.equal(G.anyOverlap(boxes, pos), false);
});

test("separate() leaves already clear boxes where they are", () => {
  const boxes = [{ id: "a", x: 0, y: 0, w: 20, h: 20 }, { id: "b", x: 200, y: 0, w: 20, h: 20 }];
  const pos = G.separate(boxes);
  assert.deepEqual(pos.get("a"), { x: 0, y: 0 }); assert.deepEqual(pos.get("b"), { x: 200, y: 0 });
});

test("label boxes grow with long, multi-line labels", () => {
  assert.ok(G.labelBox(24, "a very long account name here").w > G.labelBox(24, "ab").w);
  assert.ok(G.labelBox(24, "x\n+12 phones").h > G.labelBox(24, "x").h);
});
