"""Interactive pan-and-zoom SVG Entity-Relationship (ER) diagram renderer.

Uses only local HTML/CSS/SVG/JS (zero external CDN requests) so it works
reliably on Streamlit Community Cloud and offline environments.
"""

from __future__ import annotations

import html
import json
from typing import Any, Dict, List

import streamlit.components.v1 as components


def build_er_diagram_html(
    schema: Dict[str, Any],
    relationships: List[Dict[str, str]],
    include_inferred: bool = False,
) -> str:
    """
    Generate a self-contained interactive ER diagram HTML document.
    Only explicit foreign keys are drawn by default so no relationships are invented;
    inferred heuristic matches are shown only when explicitly enabled by the user.
    """
    tables = schema.get("tables", []) or []
    visible_rels = [
        r
        for r in (relationships or [])
        if r.get("kind", "explicit") == "explicit" or include_inferred
    ]

    # Deterministic grid layout sized cleanly to table heights
    card_w = 248
    header_h = 38
    row_h = 24
    col_gap = 92
    row_gap = 58
    cols_per_row = max(1, min(3, len(tables))) if len(tables) > 1 else 1

    # Cap displayed columns per table card cleanly for readability
    node_data = []
    positions: Dict[str, Dict[str, Any]] = {}

    row_heights: List[int] = []
    for i in range(0, len(tables), cols_per_row):
        chunk = tables[i : i + cols_per_row]
        max_cols = max(min(len(t.get("columns", [])), 12) + (1 if len(t.get("columns", [])) > 12 else 0) for t in chunk)
        row_heights.append(header_h + max(1, max_cols) * row_h + 16)

    y_cursor = 48
    for idx, tbl in enumerate(tables):
        r_idx = idx // cols_per_row
        c_idx = idx % cols_per_row
        if c_idx == 0 and r_idx > 0:
            y_cursor += row_heights[r_idx - 1] + row_gap
        x_pos = 48 + c_idx * (card_w + col_gap)
        cols = tbl.get("columns", [])
        shown_cols = cols[:12]
        extra_count = max(0, len(cols) - 12)
        card_h = header_h + max(1, len(shown_cols) + (1 if extra_count else 0)) * row_h + 14

        positions[tbl["name"]] = {
            "x": x_pos,
            "y": y_cursor,
            "w": card_w,
            "h": card_h,
            "col_y": {
                col["name"]: y_cursor + header_h + 14 + ci * row_h
                for ci, col in enumerate(shown_cols)
            },
        }

        node_data.append(
            {
                "name": tbl["name"],
                "type": str(tbl.get("type", "table")).upper(),
                "row_count": tbl.get("row_count"),
                "x": x_pos,
                "y": y_cursor,
                "w": card_w,
                "h": card_h,
                "columns": [
                    {
                        "name": c["name"],
                        "type": str(c.get("type", "")),
                        "is_pk": bool(c.get("is_pk")),
                        "is_fk": bool(c.get("is_fk")),
                    }
                    for c in shown_cols
                ],
                "extra": extra_count,
            }
        )

    total_w = 96 + cols_per_row * card_w + max(0, cols_per_row - 1) * col_gap
    total_h = y_cursor + (row_heights[-1] if row_heights else 180) + 64

    edges_svg = []
    for rel in visible_rels:
        src = positions.get(rel.get("from_table", ""))
        dst = positions.get(rel.get("to_table", ""))
        if not src or not dst:
            continue
        is_explicit = rel.get("kind", "explicit") == "explicit"
        sy = src["col_y"].get(rel.get("from_column", ""), src["y"] + src["h"] / 2)
        dy = dst["col_y"].get(rel.get("to_column", ""), dst["y"] + dst["h"] / 2)

        # Connect closest vertical sides with smooth cubic bezier
        if src["x"] < dst["x"]:
            sx, dx = src["x"] + src["w"], dst["x"]
            c1x, c2x = sx + 48, dx - 48
        elif src["x"] > dst["x"]:
            sx, dx = src["x"], dst["x"] + dst["w"]
            c1x, c2x = sx - 48, dx + 48
        else:
            sx, dx = src["x"] + src["w"], dst["x"] + dst["w"]
            c1x, c2x = sx + 64, dx + 64

        stroke = "#22D3EE" if is_explicit else "#8B5CF6"
        dash = "" if is_explicit else 'stroke-dasharray="6 5"'
        label_txt = html.escape(
            f"{rel['from_table']}.{rel['from_column']} → {rel['to_table']}.{rel['to_column']}"
            + ("" if is_explicit else " (inferred)")
        )
        edges_svg.append(
            f'<g class="er-edge" data-src="{html.escape(rel["from_table"])}" data-dst="{html.escape(rel["to_table"])}">'
            f'<title>{label_txt}</title>'
            f'<path d="M {sx} {sy} C {c1x} {sy}, {c2x} {dy}, {dx} {dy}" '
            f'fill="none" stroke="{stroke}" stroke-width="2.1" {dash} opacity="0.82" marker-end="url(#arrow-{"exp" if is_explicit else "inf"})" />'
            f'<circle cx="{sx}" cy="{sy}" r="3.5" fill="{stroke}" />'
            f"</g>"
        )

    nodes_svg = []
    for n in node_data:
        safe_name = html.escape(n["name"])
        row_badge = f"{n['row_count']:,} rows" if isinstance(n["row_count"], int) else n["type"]
        rows_html = []
        for ci, c in enumerate(n["columns"]):
            ry = n["y"] + header_h + 18 + ci * row_h
            badge = ""
            if c["is_pk"]:
                badge = '<tspan fill="#FBBF24" font-weight="700">PK </tspan>'
            elif c["is_fk"]:
                badge = '<tspan fill="#22D3EE" font-weight="700">FK </tspan>'
            cname = html.escape(c["name"][:22] + ("…" if len(c["name"]) > 22 else ""))
            ctype = html.escape(c["type"][:10])
            rows_html.append(
                f'<text x="{n["x"] + 12}" y="{ry}" font-size="11.5" fill="#E2E8F0" font-family="ui-monospace, Menlo, monospace">{badge}{cname}</text>'
                f'<text x="{n["x"] + n["w"] - 12}" y="{ry}" text-anchor="end" font-size="10.5" fill="#64748B" font-family="ui-monospace, Menlo, monospace">{ctype}</text>'
            )
        if n["extra"]:
            ey = n["y"] + header_h + 18 + len(n["columns"]) * row_h
            rows_html.append(
                f'<text x="{n["x"] + 12}" y="{ey}" font-size="11" fill="#94A3B8" font-style="italic">+ {n["extra"]} more column(s)</text>'
            )

        nodes_svg.append(
            f'<g class="er-node" data-table="{safe_name}">'
            f'<rect x="{n["x"]}" y="{n["y"]}" width="{n["w"]}" height="{n["h"]}" rx="12" fill="#0F172A" stroke="rgba(59,130,246,0.45)" stroke-width="1.3" />'
            f'<path d="M {n["x"]} {n["y"] + 12} a 12 12 0 0 1 12 -12 h {n["w"] - 24} a 12 12 0 0 1 12 12 v {header_h - 12} h -{n["w"]} z" fill="url(#hdr-grad)" />'
            f'<text x="{n["x"] + 12}" y="{n["y"] + 24}" font-size="12.5" font-weight="700" fill="#F8FAFC" font-family="system-ui, sans-serif">{html.escape(n["name"][:20] + ("…" if len(n["name"]) > 20 else ""))}</text>'
            f'<text x="{n["x"] + n["w"] - 12}" y="{n["y"] + 23}" text-anchor="end" font-size="10" fill="#7DD3FC" font-family="system-ui, sans-serif">{html.escape(row_badge)}</text>'
            f'{"".join(rows_html)}'
            f"</g>"
        )

    rel_count_label = json.dumps(
        f"{len(tables)} table{'s' if len(tables) != 1 else ''} · "
        f"{len(visible_rels)} relationship{'s' if len(visible_rels) != 1 else ''}"
    )

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: #070B14;
    color: #F1F5F9;
    font-family: system-ui, -apple-system, 'Segoe UI', sans-serif;
    overflow: hidden;
  }}
  .toolbar {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 8px 12px;
    background: rgba(15, 23, 42, 0.92);
    border-bottom: 1px solid rgba(148, 163, 184, 0.16);
    font-size: 12px;
  }}
  .controls button {{
    background: rgba(30, 41, 59, 0.9);
    border: 1px solid rgba(56, 189, 248, 0.35);
    color: #E2E8F0;
    border-radius: 7px;
    padding: 4px 10px;
    margin-left: 6px;
    cursor: pointer;
    font-weight: 600;
    font-size: 12px;
  }}
  .controls button:hover {{
    background: rgba(59, 130, 246, 0.25);
    border-color: rgba(56, 189, 248, 0.7);
  }}
  .legend {{
    display: flex;
    gap: 12px;
    align-items: center;
    color: #94A3B8;
  }}
  #stage {{
    width: 100vw;
    height: calc(100vh - 42px);
    cursor: grab;
    background-image: radial-gradient(rgba(148, 163, 184, 0.12) 1px, transparent 1px);
    background-size: 22px 22px;
  }}
  #stage:active {{ cursor: grabbing; }}
  .er-node {{ transition: opacity 0.18s ease; }}
  .er-node rect:hover {{ stroke: #22D3EE; stroke-width: 2; }}
  .er-edge {{ transition: opacity 0.18s ease; }}
</style>
</head>
<body>
  <div class="toolbar">
    <div class="legend">
      <strong style="color:#F8FAFC;">Interactive ER Diagram</strong>
      <span id="meta"></span>
      <span><span style="color:#FBBF24;font-weight:700;">PK</span> Primary Key</span>
      <span><span style="color:#22D3EE;font-weight:700;">──</span> Foreign Key</span>
      {"<span><span style='color:#8B5CF6;font-weight:700;'>┄┄</span> Inferred</span>" if include_inferred else ""}
    </div>
    <div class="controls">
      <button onclick="zoomBy(1.18)" title="Zoom in">+</button>
      <button onclick="zoomBy(0.84)" title="Zoom out">−</button>
      <button onclick="resetView()" title="Reset view">Reset</button>
    </div>
  </div>
  <svg id="stage" viewBox="0 0 {total_w} {total_h}" preserveAspectRatio="xMidYMid meet">
    <defs>
      <linearGradient id="hdr-grad" x1="0%" y1="0%" x2="100%" y2="0%">
        <stop offset="0%" stop-color="#1E3A8A" />
        <stop offset="100%" stop-color="#0E7490" />
      </linearGradient>
      <marker id="arrow-exp" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
        <path d="M 0 1 L 7 4 L 0 7 z" fill="#22D3EE" />
      </marker>
      <marker id="arrow-inf" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
        <path d="M 0 1 L 7 4 L 0 7 z" fill="#8B5CF6" />
      </marker>
    </defs>
    <g id="viewport">
      {"".join(edges_svg)}
      {"".join(nodes_svg)}
    </g>
  </svg>
  <script>
    document.getElementById("meta").textContent = {rel_count_label};
    const svg = document.getElementById("stage");
    const vp = document.getElementById("viewport");
    let scale = 1, tx = 0, ty = 0, dragging = false, sx = 0, sy = 0;

    function apply() {{
      vp.setAttribute("transform", `translate(${{tx}},${{ty}}) scale(${{scale}})`);
    }}
    function zoomBy(factor) {{
      scale = Math.max(0.35, Math.min(2.6, scale * factor));
      apply();
    }}
    function resetView() {{
      scale = 1; tx = 0; ty = 0;
      apply();
    }}
    svg.addEventListener("pointerdown", e => {{
      dragging = true; sx = e.clientX - tx; sy = e.clientY - ty;
    }});
    window.addEventListener("pointermove", e => {{
      if (!dragging) return;
      tx = e.clientX - sx; ty = e.clientY - sy;
      apply();
    }});
    window.addEventListener("pointerup", () => dragging = false);
    svg.addEventListener("wheel", e => {{
      e.preventDefault();
      zoomBy(e.deltaY < 0 ? 1.1 : 0.9);
    }}, {{ passive: false }});

    // Subtle hover highlight for connected edges
    document.querySelectorAll(".er-node").forEach(node => {{
      const tbl = node.getAttribute("data-table");
      node.addEventListener("mouseenter", () => {{
        document.querySelectorAll(".er-edge").forEach(edge => {{
          const match = edge.getAttribute("data-src") === tbl || edge.getAttribute("data-dst") === tbl;
          edge.style.opacity = match ? "1" : "0.18";
        }});
      }});
      node.addEventListener("mouseleave", () => {{
        document.querySelectorAll(".er-edge").forEach(edge => edge.style.opacity = "0.82");
      }});
    }});
  </script>
</body>
</html>"""


def render_er_diagram(
    schema: Dict[str, Any],
    relationships: List[Dict[str, str]],
    include_inferred: bool = False,
    height: int = 520,
) -> None:
    """Mount the interactive ER diagram inside Streamlit."""
    doc = build_er_diagram_html(schema, relationships, include_inferred=include_inferred)
    components.html(doc, height=height, scrolling=False)
