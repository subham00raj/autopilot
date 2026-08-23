"""
Placeholder for browser-control tools (Playwright + Chrome DevTools Protocol).

Not implemented yet. The intended design, based on prior experimentation
(see `accessibility_tree.json` / `accessibility_tree_compact.txt` /
`accessibility_tree_refs.json` at the repository root):

- `control.py`: launch a stealth Playwright/Chromium session, drive
  navigation/click/type/scroll actions, and pull the full accessibility tree
  via CDP's `Accessibility.getFullAXTree`.
- `sanitize.py`: compact that raw AX tree - strip presentational/noise nodes
  (`InlineTextBox`, `presentation`, `generic` wrappers), keep semantic
  landmarks (`heading`, `table`, `form`, `main`), truncate large repeated
  sibling lists, and assign stable `@eN` references to interactive elements
  (buttons, links, textboxes, comboboxes) that map back to a
  `backendDOMNodeId` - see `accessibility_tree_compact.txt` for the exact
  target output format.
- Tools built on top (`navigate`, `click`, `type_text`, `read_page`, ...)
  register via `@tool` from `autopilot.tools.base`, taking an `@eN` reference
  rather than a raw selector, so the agent reasons over the same compact
  tree it was shown.

`autopilot.tools.load_all_tools()` skips this package until it exports
`@tool`-decorated functions.
"""
