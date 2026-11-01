"""A picture of a case's network for reports: the pinned entities and what they are directly connected to, drawn with Pillow.

The data is gathered AS THE EXPORTING OFFICER: a jurisdiction-scoped officer only gets neighbours that are in their jurisdiction, so a report
can never carry something the officer could not see on screen. Layout is deterministic (fixed seed), so the same case draws the same picture.
Labels are Latin text (the built-in font) plus Devanagari when a Devanagari font is installed; other scripts are drawn as '?' rather than as empty boxes.
"""

from __future__ import annotations

from io import BytesIO
from typing import Optional

import networkx as nx
from PIL import Image, ImageDraw, ImageFont

from scoping import SUSPECT_IN_SCOPE

MAX_NODES = 40
TYPE_COLOR = {"person": (99, 102, 241), "phone": (3, 105, 161), "fir": (100, 116, 139), "financial_account": (162, 28, 175), "organization": (22, 101, 52),
              "location": (146, 64, 14), "vehicle": (71, 85, 105), "event": (185, 28, 28)}
NEIGHBOUR_QUERIES = {
    "person": (f"MATCH (s:Suspect {{id: $id}}) WHERE $scope IS NULL OR {SUSPECT_IN_SCOPE} "
               "OPTIONAL MATCH (s)-[:USES_PHONE]->(p:Phone) OPTIONAL MATCH (s)-[:LINKED_TO_FIR]->(f:FIR) WHERE $scope IS NULL OR f.jurisdiction = $scope "
               "RETURN collect(DISTINCT {t: 'phone', v: p.id, rel: 'uses'})[..8] + collect(DISTINCT {t: 'fir', v: f.id, rel: 'linked to'})[..8] AS n"),
    "phone": (f"MATCH (p:Phone {{id: $id}}) WHERE $scope IS NULL OR EXISTS {{ (s:Suspect)-[:USES_PHONE]->(p) WHERE {SUSPECT_IN_SCOPE} }} "
              "OPTIONAL MATCH (p)-[:CALLED]-(o:Phone) "
              "RETURN collect(DISTINCT {t: 'phone', v: o.id, rel: 'called'})[..8] AS n"),
    "financial_account": ("MATCH (a:FinancialAccount {id: $id}) WHERE $scope IS NULL OR EXISTS { (s:Suspect)-[:HOLDS_ACCOUNT]->(a) WHERE " + SUSPECT_IN_SCOPE + " } "
                          "OPTIONAL MATCH (a)-[:TRANSACTED_WITH]-(o:FinancialAccount) "
                          "RETURN collect(DISTINCT {t: 'financial_account', v: o.id, rel: 'transacted'})[..8] AS n"),
}


def collect(session, entities: list[dict], scope: Optional[str]) -> tuple[list[dict], list[tuple[str, str, str]]]:
    """(nodes [{id, label, type, pinned}], edges [(a, b, label)]) for pinned entities plus their direct neighbours, at most MAX_NODES nodes."""
    nodes: dict[str, dict] = {}
    edges: list[tuple[str, str, str]] = []
    for e in entities:
        nid = f"{e['entity_type']}:{e['entity_value']}"
        nodes.setdefault(nid, {"id": nid, "label": e["entity_value"], "type": e["entity_type"], "pinned": True})
    for e in entities:
        query = NEIGHBOUR_QUERIES.get(e["entity_type"])
        if not query or len(nodes) >= MAX_NODES:
            continue
        row = session.run(query, id=e["entity_value"], scope=scope).single()
        center = f"{e['entity_type']}:{e['entity_value']}"
        for n in (row["n"] if row else []):
            if not n.get("v") or len(nodes) >= MAX_NODES and f"{n['t']}:{n['v']}" not in nodes:
                continue
            nid = f"{n['t']}:{n['v']}"
            nodes.setdefault(nid, {"id": nid, "label": n["v"], "type": n["t"], "pinned": False})
            if nid != center:
                edges.append((center, nid, n["rel"]))
    return list(nodes.values()), edges


def _devanagari_font_path() -> "str | None":
    import glob
    for pattern in ("/usr/share/fonts/**/Lohit-Devanagari.ttf", "/usr/share/fonts/**/*Devanagari*.ttf", "/usr/share/fonts/**/*Deva*.ttf"):
        hits = sorted(glob.glob(pattern, recursive=True))
        if hits:
            return hits[0]
    return None


def _is_devanagari(c: str) -> bool:
    return "\u0900" <= c <= "\u097f"


def _latin(text: str, limit: int = 22, keep_devanagari: bool = False) -> str:
    """Latin-1 text as is; anything else becomes '?' (never an empty box). Devanagari is kept when a font for it is installed."""
    s = "".join(c if ord(c) < 256 or (keep_devanagari and _is_devanagari(c)) else "?" for c in str(text))
    return s if len(s) <= limit else s[: limit - 1] + "."


def layout(nodes: list[dict], edges: list[tuple[str, str, str]]) -> dict[str, tuple[float, float]]:
    g = nx.Graph()
    g.add_nodes_from(n["id"] for n in nodes)
    g.add_edges_from((a, b) for a, b, _ in edges)
    if not len(g):
        return {}
    return {k: (float(x), float(y)) for k, (x, y) in nx.spring_layout(g, seed=42, k=1.4 / max(len(g) ** 0.5, 1), iterations=200).items()}


def render_png(nodes: list[dict], edges: list[tuple[str, str, str]], width: int = 1100, height: int = 700) -> bytes:
    img = Image.new("RGB", (width, height), (250, 250, 252))
    draw = ImageDraw.Draw(img)
    font, small = ImageFont.load_default(size=13), ImageFont.load_default(size=11)
    deva_path = _devanagari_font_path()
    draw.rectangle([0, 0, width - 1, height - 1], outline=(200, 200, 210))
    if not nodes:
        draw.text((24, 24), "No entities are pinned to this case, so there is no network to draw.", fill=(80, 80, 90), font=font)
        buf = BytesIO(); img.save(buf, "PNG"); return buf.getvalue()
    pos = layout(nodes, edges)
    xs, ys = [p[0] for p in pos.values()], [p[1] for p in pos.values()]
    span_x, span_y = (max(xs) - min(xs)) or 1.0, (max(ys) - min(ys)) or 1.0
    margin_x, margin_y = 110, 70
    xy = {k: (margin_x + (x - min(xs)) / span_x * (width - 2 * margin_x), margin_y + (y - min(ys)) / span_y * (height - 2 * margin_y - 30)) for k, (x, y) in pos.items()}
    for a, b, rel in edges:
        draw.line([xy[a], xy[b]], fill=(170, 175, 200), width=2)
    for a, b, rel in edges:
        mx, my = (xy[a][0] + xy[b][0]) / 2, (xy[a][1] + xy[b][1]) / 2
        draw.text((mx, my), rel, fill=(120, 124, 150), font=small, anchor="mm")
    for n in nodes:
        x, y = xy[n["id"]]
        r = 13 if n["pinned"] else 9
        colour = TYPE_COLOR.get(n["type"], (90, 90, 100))
        draw.ellipse([x - r, y - r, x + r, y + r], fill=colour, outline=(255, 255, 255) if not n["pinned"] else (20, 20, 30), width=2)
        has_deva = any(_is_devanagari(c) for c in str(n["label"]))
        if has_deva and deva_path:
            draw.text((x, y + r + 9), _latin(n["label"], keep_devanagari=True), fill=(30, 30, 40), font=ImageFont.truetype(deva_path, 14, layout_engine=ImageFont.Layout.RAQM), anchor="mm")
        else:
            draw.text((x, y + r + 9), _latin(n["label"]), fill=(30, 30, 40), font=font, anchor="mm")
    lx = 14
    for kind in sorted({n["type"] for n in nodes}):
        draw.ellipse([lx, height - 24, lx + 10, height - 14], fill=TYPE_COLOR.get(kind, (90, 90, 100)))
        draw.text((lx + 16, height - 19), kind.replace("_", " "), fill=(60, 60, 70), font=small, anchor="lm")
        lx += 24 + 7 * len(kind)
    draw.text((width - 14, height - 19), "Large dot = pinned to this case. Investigative lead - verify before use.", fill=(150, 40, 30), font=small, anchor="rm")
    buf = BytesIO(); img.save(buf, "PNG")
    return buf.getvalue()
