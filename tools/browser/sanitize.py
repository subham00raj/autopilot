import os
import json
import asyncio

from dotenv import load_dotenv
from playwright.async_api import async_playwright
from playwright_stealth import Stealth

load_dotenv()


# -----------------------------------------------------------------------
# Compaction
# -----------------------------------------------------------------------
# CDP's Accessibility.getFullAXTree returns a flat list of nodes, each
# node's role/name/description wrapped in a {"type": ..., "value": ...}
# object, plus a lot of "ignored" (not exposed to assistive tech) nodes
# and redundant StaticText children whose text is already folded into
# a parent's computed accessible name. None of that is useful to an LLM
# deciding what to click/type into, so we collapse it into a small,
# indented, ref-tagged tree:
#
#   [RootWebArea] "Google"
#     [searchbox] "Search" @e1
#     [button] "Google Search" @e2
#     [link] "Gmail" @e3
#
# `@eN` refs are only assigned to interactive elements, and are backed
# by a ref -> backendDOMNodeId map so you can resolve a ref back to a
# real DOM node (via DOM.resolveNode / DOM.describeNode) to click it.
# -----------------------------------------------------------------------

INTERACTIVE_ROLES = {
    "button", "link", "textbox", "searchbox", "combobox", "listbox",
    "option", "checkbox", "radio", "menuitem", "menuitemcheckbox",
    "menuitemradio", "tab", "switch", "slider", "spinbutton",
    "textbox", "menuitem", "treeitem", "gridcell",
}

# Structural roles worth keeping even without an interactive affordance,
# because they carry information (headings, tables, images, landmarks).
STRUCTURAL_KEEP_ROLES = {
    "heading", "list", "listitem", "table", "row", "cell",
    "columnheader", "rowheader", "img", "figure", "article",
    "navigation", "main", "banner", "contentinfo", "form",
    "dialog", "alertdialog", "alert", "RootWebArea", "StaticText",
}

# Roles that are pure layout/wrapper noise and never worth a line of
# their own -- we skip emitting them but still recurse into their
# children (so we don't lose anything nested inside).
FLATTEN_ROLES = {"generic", "none", "InlineTextBox", "LineBreak", "presentation"}


def _get_value(field):
    """Pull the .value out of a CDP {"type": ..., "value": ...} field."""
    if not field:
        return ""
    return field.get("value", "")


def compact_ax_tree(ax_tree: dict, max_children_per_node: int | None = 30):
    """
    Compact a raw CDP Accessibility.getFullAXTree() result into:
      - `text`: an indented, ref-tagged string representation
      - `refs`: {ref: {"backendDOMNodeId": int, "role": str, "name": str}}
        for every interactive element, so actions can be resolved back
        to a real DOM node.

    max_children_per_node: caps how many sibling children of the same
    parent get expanded before collapsing the rest into a "+N more"
    marker. Set to None to disable. This guards against pages with huge
    repeated lists/tables (e.g. 500 product cards) blowing up the tree
    even after pruning -- without ever *truncating* an individual
    element's own content.
    """
    nodes = ax_tree.get("nodes", [])
    nodes_by_id = {n["nodeId"]: n for n in nodes}

    # Find the root: the node no other node lists as a child (or,
    # failing that, the first node with role RootWebArea).
    child_ids = {cid for n in nodes for cid in n.get("childIds", [])}
    root_candidates = [n for n in nodes if n["nodeId"] not in child_ids]
    root = root_candidates[0] if root_candidates else next(
        (n for n in nodes if _get_value(n.get("role")) == "RootWebArea"), nodes[0]
    )

    lines: list[str] = []
    refs: dict[str, dict] = {}
    ref_counter = [1]
    stats = {"raw_nodes": len(nodes), "emitted_nodes": 0, "skipped_ignored": 0}

    def visit(node_id: str, depth: int, parent_had_name: bool):
        node = nodes_by_id.get(node_id)
        if node is None:
            return

        role = _get_value(node.get("role"))
        name = _get_value(node.get("name")).strip()
        is_ignored = node.get("ignored", False)

        # Drop redundant StaticText: its text is already folded into
        # the parent's accessible name computation in almost all cases.
        if role == "StaticText" and parent_had_name:
            return

        if is_ignored:
            stats["skipped_ignored"] += 1
            emit = False
        elif role in FLATTEN_ROLES:
            emit = False
        elif role in INTERACTIVE_ROLES or role in STRUCTURAL_KEEP_ROLES:
            emit = bool(name) or role in INTERACTIVE_ROLES or role in (
                "RootWebArea", "table", "list", "heading"
            )
        else:
            emit = bool(name)

        next_depth = depth
        next_parent_had_name = parent_had_name

        if emit:
            stats["emitted_nodes"] += 1
            ref_tag = ""
            if role in INTERACTIVE_ROLES:
                ref = f"e{ref_counter[0]}"
                ref_counter[0] += 1
                refs[ref] = {
                    "backendDOMNodeId": node.get("backendDOMNodeId"),
                    "role": role,
                    "name": name,
                }
                ref_tag = f" @{ref}"

            line = "  " * depth + f"[{role}]"
            if name:
                line += f' "{name}"'
            line += ref_tag
            lines.append(line)

            next_depth = depth + 1
            next_parent_had_name = bool(name)

        child_ids_list = node.get("childIds", [])
        if max_children_per_node is not None and len(child_ids_list) > max_children_per_node:
            shown = child_ids_list[:max_children_per_node]
            hidden_count = len(child_ids_list) - max_children_per_node
            for cid in shown:
                visit(cid, next_depth, next_parent_had_name)
            lines.append("  " * next_depth + f"... (+{hidden_count} more similar items)")
        else:
            for cid in child_ids_list:
                visit(cid, next_depth, next_parent_had_name)

    visit(root["nodeId"], 0, False)

    return {"text": "\n".join(lines), "refs": refs, "stats": stats}