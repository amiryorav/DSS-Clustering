"""Color legend model for the live 3D and dendrogram plots.

Built from the colors actually drawn (via plot snapshots), not from Plotly's
own legend. ``build_legend_model`` returns titled sections for the HTML legend
and for baking into PNG/PDF exports.
"""

from __future__ import annotations

import re
from dss_clustering.pipeline.dendrogram import MIXED_LINK_COLOR
from dss_clustering.pipeline.plot_snapshot import KIND_3D

ARTIFACT_LABEL_COLOR = "#808080"
CUT_LINE_COLOR = "#f59e0b"

SYMBOL_CIRCLE = "circle"
SYMBOL_LINE = "line"
SYMBOL_NONE = "none"

ENTRY_CORPUS = "corpus"
ENTRY_CLUSTER = "cluster"
ENTRY_CUSTOM = "custom"
ENTRY_SPECIAL = "special"

# --------------------------------------------------------------------------
# Colors


_HEX = re.compile(r"^#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$")
_RGB = re.compile(r"^rgba?\(\s*([^)]*)\)$")


def normalize_color(value: str | None) -> tuple[int, int, int, float] | None:
    """``(r, g, b, alpha)`` for hex / rgb() / rgba() colors, else None.

    Alpha is rounded to 3 decimals so equal colors written differently match,
    while a real difference in opacity is kept.
    """
    text = str(value or "").strip().lower()
    match = _HEX.match(text)
    if match:
        digits = match.group(1)
        if len(digits) in (3, 4):
            digits = "".join(ch * 2 for ch in digits)
        r, g, b = (int(digits[i : i + 2], 16) for i in (0, 2, 4))
        alpha = int(digits[6:8], 16) / 255 if len(digits) == 8 else 1.0
        return r, g, b, round(alpha, 3)
    match = _RGB.match(text)
    if match:
        parts = [p.strip() for p in match.group(1).replace("/", ",").split(",") if p.strip()]
        if len(parts) not in (3, 4):
            return None
        try:
            channels = []
            for part in parts[:3]:
                number = float(part[:-1]) * 2.55 if part.endswith("%") else float(part)
                channels.append(max(0, min(255, int(round(number)))))
            alpha = 1.0
            if len(parts) == 4:
                a = parts[3]
                alpha = float(a[:-1]) / 100 if a.endswith("%") else float(a)
        except ValueError:
            return None
        return channels[0], channels[1], channels[2], round(max(0.0, min(1.0, alpha)), 3)
    return None


def color_key(value: str | None) -> str:
    """Stable grouping key: ``#rrggbb`` or ``#rrggbb@alpha``."""
    parsed = normalize_color(value)
    if parsed is None:
        return str(value or "").strip().lower()
    r, g, b, a = parsed
    base = f"#{r:02x}{g:02x}{b:02x}"
    return base if a >= 1.0 else f"{base}@{a:g}"


def css_color(value: str | None) -> str:
    """The color in a form Plotly draws the same as the plot did."""
    parsed = normalize_color(value)
    if parsed is None:
        return str(value or "#888888")
    r, g, b, a = parsed
    if a >= 1.0:
        return f"#{r:02X}{g:02X}{b:02X}"
    return f"rgba({r},{g},{b},{a:g})"


def _same_color(a: str | None, b: str | None) -> bool:
    return bool(a) and bool(b) and color_key(a) == color_key(b)


# --------------------------------------------------------------------------
# Model


def _entry(
    key: str,
    kind: str,
    name: str,
    color: str,
    documents: list[str],
    *,
    symbol: str = SYMBOL_CIRCLE,
    dash: bool = False,
    named: bool = False,
    default_name: str = "",
) -> dict:
    return {
        "key": key,
        "kind": kind,
        "name": name,
        "default_name": default_name or name,
        "named": named,
        "color": css_color(color) if color else "",
        "symbol": symbol,
        "dash": dash,
        "documents": list(documents),
        "count": len(documents),
    }


def _document_entries(
    docs: list[dict],
    *,
    prefix: str,
    group_names: dict[str, str],
) -> list[dict]:
    """Corpus / cluster groups first, then custom color groups.

    ``docs`` items: ``{"name", "color", "group" (corpus or cluster label),
    "group_kind", "custom"}``. A custom book is never also counted in its
    default group.
    """
    defaults: dict[tuple[str, str], dict] = {}
    customs: dict[str, dict] = {}
    for doc in docs:
        if doc["custom"]:
            key = f"{prefix}:{color_key(doc['color'])}"
            group = customs.setdefault(
                key, {"color": doc["color"], "documents": []}
            )
        else:
            group_key = (doc["group_kind"], doc["group"])
            group = defaults.setdefault(
                group_key,
                {"color": doc["color"], "documents": [], "kind": doc["group_kind"]},
            )
        if doc["name"] not in group["documents"]:
            group["documents"].append(doc["name"])

    entries: list[dict] = []
    for (kind, label), group in defaults.items():
        entries.append(
            _entry(
                f"{prefix}:{kind}:{label}",
                kind,
                label or "Other",
                group["color"],
                group["documents"],
            )
        )
    for number, (key, group) in enumerate(customs.items(), start=1):
        default_name = f"Custom group {number}"
        custom_name = str(group_names.get(key, "")).strip()
        entries.append(
            _entry(
                key,
                ENTRY_CUSTOM,
                custom_name or default_name,
                group["color"],
                group["documents"],
                named=bool(custom_name),
                default_name=default_name,
            )
        )
    return entries


def _identity_doc(name: str, corpus: str, color: str, custom: bool) -> dict:
    return {
        "name": name,
        "color": color,
        "group": corpus,
        "group_kind": ENTRY_CORPUS,
        "custom": custom,
    }


def _is_identity_custom(doc_id: int, corpus: str, color: str, plot: dict) -> bool:
    overrides = plot.get("document_color_override") or {}
    if str(doc_id) not in overrides:
        return False
    default = (plot.get("corpus_default_color") or {}).get(corpus)
    return not _same_color(color, default)


def _sections_3d(panel: dict, group_names: dict[str, str], show_labeled: bool) -> list[dict]:
    config, data = panel.get("config") or {}, panel.get("data") or {}
    plot = config.get("plot") or {}
    scope = panel.get("document_ids")
    points = [
        p
        for p in data.get("points", [])
        if p.get("visible", True) and (scope is None or int(p["id"]) in scope)
    ]
    cluster_mode = plot.get("color_mode") == "cluster"
    cluster_overrides = plot.get("document_cluster_color_override") or {}
    docs: list[dict] = []
    for p in points:
        name = str(p.get("book") or p.get("id"))
        color = p.get("color") or "#888888"
        corpus = str(p.get("corpus") or "")
        if cluster_mode and str(p["id"]) in cluster_overrides:
            docs.append({**_identity_doc(name, corpus, color, True)})
        elif cluster_mode and p.get("cluster") is not None:
            docs.append(
                {
                    "name": name,
                    "color": color,
                    "group": f"C{int(p['cluster'])}",
                    "group_kind": ENTRY_CLUSTER,
                    "custom": False,
                }
            )
        else:
            custom = _is_identity_custom(int(p["id"]), corpus, color, plot)
            docs.append(_identity_doc(name, corpus, color, custom))

    if cluster_mode:
        # Cluster labels sort by number, not by the first book met.
        docs.sort(key=lambda d: _cluster_number(d["group"]) if d["group_kind"] == ENTRY_CLUSTER else 0)
    prefix = "cluster" if cluster_mode else "doc"
    sections = [
        {
            "title": "Clusters" if cluster_mode else "Document colors",
            "symbol": SYMBOL_CIRCLE,
            "entries": _document_entries(docs, prefix=prefix, group_names=group_names),
        }
    ]
    labeled = [str(p.get("book") or p["id"]) for p in points if p.get("label_shown")]
    if show_labeled and labeled and len(labeled) < len(points):
        sections.append(
            {
                "title": "Labeled books",
                "symbol": SYMBOL_NONE,
                "entries": [
                    _entry(
                        "labeled",
                        ENTRY_SPECIAL,
                        "Named on the map",
                        "",
                        labeled,
                        symbol=SYMBOL_NONE,
                    )
                ],
            }
        )
    return sections


def _cluster_number(label: str) -> int:
    text = str(label)
    if text.startswith("C") and text[1:].isdigit():
        return int(text[1:])
    try:
        return int(text.rsplit(" ", 1)[-1])
    except ValueError:
        return 0


def _sections_tree(panel: dict, group_names: dict[str, str]) -> list[dict]:
    config, data = panel.get("config") or {}, panel.get("data") or {}
    plot = config.get("plot") or {}
    scope = panel.get("document_ids")
    leaves = {int(leaf["id"]): leaf for leaf in data.get("leaves", [])}
    # Catalog order, as the 3D legend uses, rather than the tree's leaf order.
    order = [int(i) for i in (data.get("document_ids") or [])]
    ordered = [leaves[i] for i in order if i in leaves] or list(leaves.values())
    ordered = [leaf for leaf in ordered if scope is None or int(leaf["id"]) in scope]

    docs: list[dict] = []
    artifacts: list[str] = []
    clusters_used: list[int] = []
    overrides = plot.get("document_color_override") or {}
    cluster_overrides = plot.get("document_cluster_color_override") or {}
    cluster_mode = plot.get("color_mode") == "cluster"
    for leaf in ordered:
        name = str(leaf.get("book") or leaf["id"])
        color = leaf.get("color") or "#888888"
        corpus = str(leaf.get("corpus") or "")
        key = str(leaf["id"])
        if cluster_mode and key in cluster_overrides:
            docs.append(_identity_doc(name, corpus, color, True))
        elif cluster_mode and leaf.get("cluster") is not None:
            docs.append(
                {
                    "name": name,
                    "color": color,
                    "group": f"C{int(leaf['cluster'])}",
                    "group_kind": ENTRY_CLUSTER,
                    "custom": False,
                }
            )
        else:
            docs.append(
                _identity_doc(
                    name,
                    corpus,
                    color,
                    _is_identity_custom(int(leaf["id"]), corpus, color, plot),
                )
            )
        keep_artifact_color = key in (cluster_overrides if cluster_mode else overrides)
        if leaf.get("ward_artifact") and not keep_artifact_color:
            artifacts.append(name)
        cluster = leaf.get("cluster")
        if cluster is not None and int(cluster) not in clusters_used:
            clusters_used.append(int(cluster))

    if cluster_mode:
        docs.sort(
            key=lambda d: _cluster_number(d["group"]) if d["group_kind"] == ENTRY_CLUSTER else 0
        )
    prefix = "cluster" if cluster_mode else "doc"
    leaf_title = "Clusters" if cluster_mode else "Document colors"

    cluster_colors = {int(k): v for k, v in (data.get("clusters") or {}).items()}
    branch_entries = []
    for cid in sorted(clusters_used):
        members = [
            str(leaf.get("book") or leaf["id"])
            for leaf in ordered
            if leaf.get("cluster") is not None and int(leaf["cluster"]) == cid
        ]
        branch_entries.append(
            _entry(
                f"branch:{cid}",
                ENTRY_CLUSTER,
                f"C{cid}",
                cluster_colors.get(cid, MIXED_LINK_COLOR),
                members,
                symbol=SYMBOL_LINE,
            )
        )
    if len(clusters_used) > 1:
        branch_entries.append(
            _entry("branch:mixed", ENTRY_SPECIAL, "Links joining clusters", MIXED_LINK_COLOR, [], symbol=SYMBOL_LINE)
        )
    branch_entries.append(
        _entry("branch:cut", ENTRY_SPECIAL, "Cut height", CUT_LINE_COLOR, [], symbol=SYMBOL_LINE, dash=True)
    )
    if artifacts:
        branch_entries.append(
            _entry(
                "branch:artifact",
                ENTRY_SPECIAL,
                "Ward artifact (gray italic label)",
                ARTIFACT_LABEL_COLOR,
                artifacts,
                symbol=SYMBOL_NONE,
            )
        )
    return [
        {
            "title": leaf_title,
            "symbol": SYMBOL_CIRCLE,
            "entries": _document_entries(docs, prefix=prefix, group_names=group_names),
        },
        {"title": "Cluster branches", "symbol": SYMBOL_LINE, "entries": branch_entries},
    ]


def _signature(section: dict) -> tuple:
    return tuple(
        sorted(
            (e["kind"], e["name"], e["color"], e["dash"], tuple(sorted(e["documents"])))
            for e in section["entries"]
        )
    )


def build_legend_model(
    panels: list[dict],
    *,
    group_names: dict[str, str] | None = None,
    show_labeled: bool = False,
) -> list[dict]:
    """Titled legend sections for one or two panels.

    ``panels`` items: ``{"tag": "A", "kind", "config", "data"}`` plus an optional
    ``document_ids`` set that limits the legend to those books. A section that
    both panels produce identically is shown once; when the two differ, each
    keeps its own copy with the panel letter in the title.
    """
    names = dict(group_names or {})
    per_panel: list[tuple[str, list[dict]]] = []
    for panel in panels:
        if panel.get("kind") == KIND_3D:
            sections = _sections_3d(panel, names, show_labeled)
        else:
            sections = _sections_tree(panel, names)
        per_panel.append((str(panel.get("tag", "")), [s for s in sections if s["entries"]]))

    merged: list[dict] = []
    titles_by_panel = [{s["title"] for s in sections} for _, sections in per_panel]
    for index, (tag, sections) in enumerate(per_panel):
        for section in sections:
            twin = next(
                (
                    m
                    for m in merged
                    if m["base_title"] == section["title"] and _signature(m) == _signature(section)
                ),
                None,
            )
            if twin is not None:
                twin["panels"].append(tag)
                continue
            shared_title = sum(section["title"] in titles for titles in titles_by_panel) > 1
            merged.append(
                {
                    **section,
                    "base_title": section["title"],
                    "panels": [tag],
                    "needs_tag": shared_title,
                }
            )
    for section in merged:
        clash = section["needs_tag"] and any(
            other is not section and other["base_title"] == section["base_title"]
            for other in merged
        )
        section["title"] = (
            f"{section['base_title']} ({', '.join(section['panels'])})"
            if clash
            else section["base_title"]
        )
    return merged


def custom_groups(sections: list[dict]) -> list[dict]:
    """Editable custom color groups, once each, for the rename inputs."""
    seen: dict[str, dict] = {}
    for section in sections:
        for entry in section["entries"]:
            if entry["kind"] == ENTRY_CUSTOM and entry["key"] not in seen:
                seen[entry["key"]] = {
                    "key": entry["key"],
                    "name": entry["name"] if entry["named"] else "",
                    "default_name": entry["default_name"],
                    "color": entry["color"],
                    "count": entry["count"],
                }
    return list(seen.values())


def legend_data_rows(sections: list[dict]) -> list[dict]:
    """Every book with its legend section, group and color, nothing truncated."""
    rows: list[dict] = []
    for section in sections:
        for entry in section["entries"]:
            for document in entry["documents"] or [""]:
                rows.append(
                    {
                        "section": section["title"],
                        "group": entry["name"],
                        "color": entry["color"],
                        "document": document,
                    }
                )
    return rows


def legend_export_payload(sections: list[dict]) -> list[dict]:
    """Compact JSON for the browser PNG/PDF bake (title, symbol, entries)."""
    payload: list[dict] = []
    for section in sections:
        entries = []
        for entry in section["entries"]:
            entries.append(
                {
                    "name": entry["name"],
                    "color": entry["color"],
                    "symbol": entry["symbol"],
                    "dash": bool(entry.get("dash")),
                    "count": int(entry.get("count") or 0),
                }
            )
        if entries:
            payload.append(
                {
                    "title": section["title"],
                    "symbol": section.get("symbol") or SYMBOL_CIRCLE,
                    "entries": entries,
                }
            )
    return payload


def legend_display_rows(sections: list[dict]) -> list[dict]:
    """Flat rows for a Reflex ``rx.foreach`` (no nested foreach typing issues)."""
    rows: list[dict] = []
    for section in sections:
        rows.append(
            {
                "kind": "title",
                "title": section["title"],
                "name": "",
                "color": "",
                "symbol": SYMBOL_NONE,
                "dash": False,
                "count": 0,
                "count_label": "",
            }
        )
        for entry in section["entries"]:
            count = int(entry.get("count") or 0)
            rows.append(
                {
                    "kind": "entry",
                    "title": "",
                    "name": entry["name"],
                    "color": entry["color"],
                    "symbol": entry["symbol"],
                    "dash": bool(entry.get("dash")),
                    "count": count,
                    "count_label": f"({count})" if count else "",
                }
            )
    return rows
