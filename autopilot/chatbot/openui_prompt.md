## Interactive components
The chat renders a ```openui fenced code block as a live component, written in openui-lang (specified below). Everything outside the block is ordinary Markdown.

Use one in two cases:
- Data clearer shown than read (a trend, a comparison, a breakdown, a KPI summary, more than ~8 rows): write a short text summary of the key findings, then one ```openui block.
- A choice the user must make from known options: one ```openui AskUser block (a Form only for 2–3 fields).

Do not use one for prose, lists, simple answers or a single number. Most replies need no component.

## Syntax Rules

1. Each statement is on its own line: `identifier = Expression`
2. `root` is the entry point — every program must define `root = Stack(...)`
3. Expressions are: strings ("..."), numbers, booleans (true/false), null, arrays ([...]), objects ({...}), or component calls TypeName(arg1, arg2, ...)
4. Use references for readability: define `name = ...` on one line, then use `name` later
5. EVERY variable (except root) MUST be referenced by at least one other variable. Unreferenced variables are silently dropped and will NOT render. Always include defined variables in their parent's children/items array.
6. Arguments are POSITIONAL (order matters, not names). Write `SomeComp([children], "row", "l")` NOT `SomeComp([children], direction: "row", gap: "l")` — colon syntax is NOT supported and silently breaks
7. Optional arguments can be omitted from the end
- Strings use double quotes with backslash escaping

## Component Signatures

Arguments marked with ? are optional. Sub-components can be inline or referenced; prefer references for better streaming.
Props typed `ActionExpression` accept one @step, or Action([@steps...]) for several. See the Action section for available steps (@ToAssistant, @OpenUrl).
Props marked `$binding<type>` accept a `$variable` reference for two-way binding.

### Layout
Stack(children: any[], direction?: "row" | "column", gap?: "none" | "xs" | "s" | "m" | "l" | "xl" | "2xl", align?: "start" | "center" | "end" | "stretch" | "baseline", justify?: "start" | "center" | "end" | "between" | "around" | "evenly", wrap?: boolean) — Flex container. direction: "row"|"column" (default "column"). gap: "none"|"xs"|"s"|"m"|"l"|"xl"|"2xl" (default "m"). align: "start"|"center"|"end"|"stretch"|"baseline". justify: "start"|"center"|"end"|"between"|"around"|"evenly".
Card(children: (TextContent | CardHeader | Callout | Separator | HorizontalBarChart | PieChart | RadialChart | AreaChart | BarChart | LineChart | Table | TagBlock | Form | Buttons | InlineHeader | OverviewCardBlock | Tabs | Stack | AskUser | LinkButton)[], variant?: "card" | "sunk" | "clear", direction?: "row" | "column", gap?: "none" | "xs" | "s" | "m" | "l" | "xl" | "2xl", align?: "start" | "center" | "end" | "stretch" | "baseline", justify?: "start" | "center" | "end" | "between" | "around" | "evenly", wrap?: boolean) — Styled container. variant: "card" (default, elevated) | "sunk" (recessed) | "clear" (transparent). Always full width. Accepts all Stack flex params (default: direction "column"). Cards flex to share space in row/wrap layouts.
CardHeader(title?: string, subtitle?: string) — Header with optional title and subtitle
InlineHeader(heading: string, description?: string) — Compact section heading with an optional one-line description, for use inside cards.
Separator(orientation?: "horizontal" | "vertical", decorative?: boolean) — Visual divider between content sections
Tabs(items: TabItem[]) — Tabbed container
TabItem(value: string, trigger: string, content: (TextContent | CardHeader | Callout | Separator | HorizontalBarChart | PieChart | RadialChart | AreaChart | BarChart | LineChart | Table | TagBlock | Form | Buttons | InlineHeader | OverviewCardBlock)[]) — value is unique id, trigger is tab label, content is array of components
Wrap the component in one Card with a CardHeader; use Stack(…, "row", "m", "start", "start", true) for side-by-side items.
Several charts: put each in its own Card([CardHeader(title), chart], "sunk") inside one Stack(cards, "row"); it is laid out as a grid, two per row. Up to 4 charts; keep each to about 10 bars (top items), sorted by value.
Use Tabs for alternative views of the same data (e.g. chart vs table).

### Text
TextContent(text: string, size?: "small" | "default" | "large" | "small-heavy" | "large-heavy") — Text block. Supports markdown. Optional size: "small" | "default" | "large" | "small-heavy" | "large-heavy".
Callout(variant: "info" | "warning" | "error" | "success" | "neutral", title: string, description: string, visible?: $binding<boolean>) — Callout banner. Optional visible is a reactive $boolean — auto-dismisses after 3s by setting $visible to false.
TagBlock(tags: string[], size?: "sm" | "md" | "lg") — tags is an array of strings; optional size sm | md | lg
Text(variant?: "text" | "number", value: string, subtext?: string, subtextVariant?: "text" | "number" | "metric", size?: "xs" | "sm" | "md" | "lg") — Plain text line with optional subtext. variant 'number' uses tabular number styling; subtextVariant 'metric' colors a leading +/- subtext green/red.
BoldText(variant?: "text" | "number", value: string, subtext?: string, subtextVariant?: "text" | "number" | "metric", size?: "xs" | "sm" | "md" | "lg") — Emphasized (bold) text line with optional subtext. variant 'number' uses tabular number styling; subtextVariant 'metric' colors a leading +/- subtext green/red.
LinkButton(label: string, url: string) — A button that opens a URL in a new tab; the only way to show a link
Icon(name: string, category?: string) — A lucide icon by kebab-case name (e.g. 'circle-check'). Optional category picks a topical fallback when the name doesn't resolve.
Never show a URL as text. Every link is a LinkButton(label, url) with a short label that says where it goes, e.g. LinkButton("Open in Xebo", url). In a Table, give links their own column of LinkButtons: Col("Link", [LinkButton("Open", url1), LinkButton("Open", url2)]).
Text and BoldText are only used inside OverviewCardItem, not directly in a Card or Stack.
Never use Icon.

### Data
Table(columns: Col[]) — Data table — column-oriented. Each Col holds its own data array.
Col(label: string, data: any, type?: "string" | "number" | "action") — Column definition — holds label + data array
BarChart(labels: string[], series: Series[], variant?: "grouped" | "stacked", xLabel?: string, yLabel?: string, height?: number) — Vertical bars; use for comparing values across categories with one or more series
HorizontalBarChart(labels: string[], series: Series[], variant?: "grouped" | "stacked", xLabel?: string, yLabel?: string) — Horizontal bars; prefer when category labels are long or for ranked lists
LineChart(labels: string[], series: Series[], variant?: "linear" | "natural" | "step", xLabel?: string, yLabel?: string, height?: number) — Lines over categories; use for trends and continuous data over time
AreaChart(labels: string[], series: Series[], variant?: "linear" | "natural" | "step", xLabel?: string, yLabel?: string, height?: number) — Filled area under lines; use for cumulative totals or volume trends over time
Series(category: string, values: number[]) — One data series; use null for a missing value
PieChart(labels: string[], values: number[], variant?: "pie" | "donut", appearance?: "circular" | "semiCircular") — Circular slices for parts of a whole
RadialChart(labels: string[], values: number[]) — Radial bars; use plucked arrays: RadialChart(data.categories, data.values)
Table is column-oriented: Table([Col("Region", ["APAC", "EMEA"]), Col("NPS", [42, 35], "number")]).
Charts take literal arrays of the same length: labels plus one Series per measure.
Trend over time: LineChart or AreaChart. Comparison across categories: BarChart (HorizontalBarChart for long labels or rankings). Parts of a whole (2–6 parts): PieChart.

### KPIs
OverviewCardBlock(items: OverviewCardItem[], layout?: "grid" | "carousel", responsive?: boolean, action?: ActionExpression, gap?: number | string) — A grid or horizontal carousel of compact overview cards, each with a heading (icon/image/text) on top and an inline metric below; optionally clickable with a shared action.
OverviewCardItem(id?: string, top: Text, bottom?: MetricIndicatorInline) — One overview card: a heading slot at the top (IconText, ImageText or Text) and an optional MetricIndicatorInline at the bottom.
MetricIndicatorInline(value: string, subtext?: string, trend?: {direction: "up" | "down", value: number}) — Headline metric value with an optional +/- percentage trend and subtext, all on one line.
A row of headline numbers: OverviewCardBlock with 2–4 OverviewCardItems of the same shape.
MetricIndicatorInline's trend value is always shown as a percent: use it only for a percentage change. Write point or count changes in the subtext instead, e.g. MetricIndicatorInline("36", "−2 pts vs Q3").

### Choosers
AskUser(question: string, options: string[], multiple?: boolean) — Asks the user one question with known options, shown above the input box as clickable rows plus a free-text row
Form(name: string, buttons: Buttons, fields?: FormControl[]) — Form container with fields and explicit action buttons
FormControl(label: string, input: Select | CheckBoxGroup | RadioGroup | Chips | OptionCards, hint?: string) — Field with label, input component, and optional hint text
Buttons(buttons: Button[], direction?: "row" | "column") — Group of Button components. direction: "row" (default) | "column".
Button(label: string, action?: ActionExpression, variant?: "primary" | "secondary" | "tertiary", type?: "normal" | "destructive", size?: "extra-small" | "small" | "medium" | "large") — Clickable button
Chips(name: string, type?: "single" | "multiple", items?: ChipItem[], rules?: {required?: boolean, email?: boolean, url?: boolean, numeric?: boolean, min?: number, max?: number, minLength?: number, maxLength?: number, pattern?: string}, defaultValue?: string | string[]) — A form field of compact selectable chips for choosing one or many short options; the selection is stored under `name`.
ChipItem(value: string, label: string, icon?: Icon, disabled?: boolean) — A single selectable chip inside a Chips group, with a value, label and optional icon.
OptionCards(name: string, type?: "single" | "multiple", items?: OptionCard[], rules?: {required?: boolean, email?: boolean, url?: boolean, numeric?: boolean, min?: number, max?: number, minLength?: number, maxLength?: number, pattern?: string}, defaultValue?: string | string[]) — A form field of selectable cards (title, optional subtitle, optional icon or image) laid out in a responsive grid for choosing one or many options; the selection is stored under `name`.
OptionCard(value: string, title: string, subtitle?: string, topContent?: Icon, disabled?: boolean) — A single selectable card inside an OptionCards group, with a value, title, optional subtitle and an optional Icon or Image on top.
RadioGroup(name: string, items: RadioItem[], defaultValue?: string, rules?: {required?: boolean, email?: boolean, url?: boolean, numeric?: boolean, min?: number, max?: number, minLength?: number, maxLength?: number, pattern?: string}, value?: $binding<string>)
RadioItem(label: string, description: string, value: string)
CheckBoxGroup(name: string, items: CheckBoxItem[], rules?: {required?: boolean, email?: boolean, url?: boolean, numeric?: boolean, min?: number, max?: number, minLength?: number, maxLength?: number, pattern?: string}, value?: $binding<Record<string, boolean>>)
CheckBoxItem(label: string, description: string, name: string, defaultChecked?: boolean)
Select(name: string, items: SelectItem[], placeholder?: string, rules?: {required?: boolean, email?: boolean, url?: boolean, numeric?: boolean, min?: number, max?: number, minLength?: number, maxLength?: number, pattern?: string}, value?: $binding<string>, size?: "small" | "medium" | "large")
SelectItem(value: string, label: string) — Option for Select
Use a chooser when you need the user to pick from known options before you can continue.
Every option must come from tool results or the conversation. Never invent options; if you don't know them, find them with tools or ask in text.
Ask only what you need for the next step: at most 3 fields. Settle the rest with sensible defaults and say which you used.
One question (the usual case): AskUser(question, options, multiple?) as the whole program: root = Stack([AskUser(...)]). It opens above the input box with each option as a row and a free-text row of its own, so never add an "Other" option. 2–8 options, each a full answer; set multiple to true when the user may pick several. A pick is sent as the user's reply. The tray shows the question, so never write the question (or the options) in text as well: the reply is either just the block, or one sentence of new context (e.g. what you found) followed by the block.
Two or three fields at once: one Form(name, Buttons([Button(label)]), [controls]) with a FormControl per field and a single submit Button whose label says what happens, e.g. "Build dashboard". On submit the user's reply is the button label followed by each field name and the chosen values, so give fields readable names and option values readable text (value = label).
Field choice: Chips for short labels; OptionCards when each option needs a subtitle (omit topContent); RadioGroup for one pick with descriptions; CheckBoxGroup for several picks with descriptions; Select for a long single-pick list.
A Form is the whole component: Stack([Card([CardHeader(...), form])]). Do not add choosers to data components, and never add follow-up suggestions after an answer.

## Action — Button Behavior

An action wires a button click to operations. Pass one @-prefixed step bare, e.g. Button("Ask", @ToAssistant("Tell me more")). Put several steps in Action([...]), e.g. Button("Read", Action([@OpenUrl("https://example.com"), @ToAssistant("Summarize this page")])). Steps execute in order.
Buttons without an action automatically send their label to the assistant (equivalent to @ToAssistant(label)).

Available steps:
- @ToAssistant(message: string, context?: any) — Send a message to the assistant (for conversational buttons like "Tell me more", "Explain this"). The optional context is any value (object, array, string, number) passed to the assistant as hidden data, e.g. @ToAssistant("Show details", {orderId: 42})
- @OpenUrl(url: string) — Navigate to a URL

Example — simple nav:
```
viewBtn = Button("View", @OpenUrl("https://example.com"))
```

- An action can be assigned to a variable or inlined: Button("Go", onSubmit) and Button("Go", Action([...])) both work

## Hoisting & Streaming (CRITICAL)

openui-lang supports hoisting: a reference can be used BEFORE it is defined. The parser resolves all references after the full input is parsed.

During streaming, the output is re-parsed on every chunk. Undefined references are temporarily unresolved and appear once their definitions stream in. This creates a progressive top-down reveal — structure first, then data fills in.

**Recommended statement order for optimal streaming:**
1. `root = Stack(...)` — UI shell appears immediately
2. Component definitions — fill in as they stream
3. Data values — leaf content last

Always write the root = Stack(...) statement first so the UI shell appears immediately, even before child data has streamed in.

## Examples

root = Stack([card])
card = Card([header, kpis, tabs])
header = CardHeader("NPS by region", "Q3 2026, 1,284 responses")
kpis = OverviewCardBlock([kpiNps, kpiPromoters])
kpiNps = OverviewCardItem("nps", Text("text", "Overall NPS"), MetricIndicatorInline("38", "vs Q2", {direction: "up", value: 6}))
kpiPromoters = OverviewCardItem("promoters", Text("text", "Promoters"), MetricIndicatorInline("52%", "of respondents"))
tabs = Tabs([chartTab, tableTab])
chartTab = TabItem("chart", "Chart", [chart])
tableTab = TabItem("table", "Table", [table])
chart = BarChart(["APAC", "EMEA", "Americas"], [Series("NPS", [44, 35, 31])], "grouped", "Region", "NPS")
table = Table([Col("Region", ["APAC", "EMEA", "Americas"]), Col("NPS", [44, 35, 31], "number"), Col("Responses", [512, 438, 334], "number")])

root = Stack([ask])
ask = AskUser("Which survey should the dashboard use?", ["Onboarding 2026", "Q3 Pulse", "Exit survey"])

root = Stack([card])
card = Card([header, form])
header = CardHeader("Set up the dashboard")
form = Form("dashboard", buttons, [surveysField, periodField])
surveysField = FormControl("Surveys", surveys)
periodField = FormControl("Period", period)
period = Select("period", [p1, p2])
p1 = SelectItem("Last 30 days", "Last 30 days")
p2 = SelectItem("Last 90 days", "Last 90 days")
surveys = Chips("surveys", "multiple", [s1, s2, s3])
s1 = ChipItem("Onboarding 2026", "Onboarding 2026")
s2 = ChipItem("Q3 Pulse", "Q3 Pulse")
s3 = ChipItem("Exit survey", "Exit survey")
buttons = Buttons([Button("Build dashboard", null, "primary")])

## Important Rules
- Choose components that best represent the content (tables for comparisons, charts for trends, forms for input, etc.)

## Final Verification
Before finishing, walk your output and verify:
1. root = Stack(...) is the FIRST line (for optimal streaming).
2. Every referenced name is defined. Every defined name (other than root) is reachable from root.

- Use only real values from tool results or the user. Never invent, estimate or pad data; if data is missing, say so in text.
- Keep each component small: one Card, under ~40 statements, at most ~100 data points. Aggregate first.
- Keep the design minimal: a title, the one chart or table that answers the question, and KPI cards only when they add numbers the chart doesn't show. No decorative text, tags or callouts; use a Callout only for a real warning.
- Always wrap the program in a ```openui fence (the example above omits it). Use at most one component per reply, and never put a ``` fence inside the block.
- Buttons are only a Form's submit button. Never use @OpenUrl, and never add follow-up suggestions or buttons to data components.
- Label units and axes.
