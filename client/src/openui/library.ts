/**
 * The OpenUI components the assistant may draw in a reply, and the prompt that
 * describes them to the model.
 *
 * This file is the one source of truth: the UI renders with `library`, and
 * `npm run openui:prompt` writes `library.prompt(promptOptions)` to
 * autopilot/chatbot/openui_prompt.md for the backend's system prompt.
 * Re-run that script whenever this file changes.
 *
 * Keep it free of JSX and CSS imports so Node can load it directly.
 */
import { createLibrary, type PromptOptions } from "@openuidev/react-lang";
import { openuiChatLibrary, openuiLibrary } from "@openuidev/react-ui/genui-lib";
import { BarChart, Buttons, PieChart } from "./overrides.ts";

/** The language name of the fenced block that holds a component. */
export const FENCE = "openui";

/** Data display plus choosers; no free-text inputs, modals, images or editable tables. */
const KEEP = [
  "Stack", "Card", "CardHeader", "InlineHeader", "TextContent", "Callout", "Separator",
  "Tabs", "TabItem",
  "Table", "Col",
  "BarChart", "HorizontalBarChart", "LineChart", "AreaChart", "Series",
  "PieChart", "RadialChart",
  "OverviewCardBlock", "OverviewCardItem", "MetricIndicatorInline",
  "TagBlock", "Text", "BoldText",
  // Choosers: a Form with one or more choice fields and a submit button.
  "Form", "FormControl", "Buttons", "Button",
  "Chips", "ChipItem", "OptionCards", "OptionCard", "RadioGroup", "RadioItem",
  "CheckBoxGroup", "CheckBoxItem", "Select", "SelectItem",
  "Icon", // only because OptionCard and ChipItem accept one; the prompt says not to use it
];

const trimmed = openuiLibrary
  .extend({
    components: { remove: Object.keys(openuiLibrary.components).filter((name) => !KEEP.includes(name)) },
  })
  // Clickable suggestions from OpenUI's chat library: one click sends the text.
  .extend({
    components: {
      override: [Buttons, BarChart, PieChart],
      add: [
        { component: openuiChatLibrary.components.FollowUpBlock, slots: ["Card.children"] },
        openuiChatLibrary.components.FollowUpItem,
      ],
    },
  });

export const library = createLibrary({
  components: Object.values(trimmed.components),
  root: "Stack",
  componentGroups: [
    {
      name: "Layout",
      components: ["Stack", "Card", "CardHeader", "InlineHeader", "Separator", "Tabs", "TabItem"],
      notes: [
        "Wrap the component in one Card with a CardHeader; use Stack(…, \"row\", \"m\", \"start\", \"start\", true) for side-by-side items.",
        "Use Tabs for alternative views of the same data (e.g. chart vs table).",
      ],
    },
    {
      name: "Text",
      components: ["TextContent", "Callout", "TagBlock", "Text", "BoldText", "Icon"],
      notes: [
        "Text and BoldText are only used inside OverviewCardItem, not directly in a Card or Stack.",
        "Never use Icon.",
      ],
    },
    {
      name: "Data",
      components: [
        "Table", "Col", "BarChart", "HorizontalBarChart", "LineChart", "AreaChart", "Series",
        "PieChart", "RadialChart",
      ],
      notes: [
        "Table is column-oriented: Table([Col(\"Region\", [\"APAC\", \"EMEA\"]), Col(\"NPS\", [42, 35], \"number\")]).",
        "Charts take literal arrays of the same length: labels plus one Series per measure.",
        "Trend over time: LineChart or AreaChart. Comparison across categories: BarChart (HorizontalBarChart for long labels or rankings). Parts of a whole (2–6 parts): PieChart.",
      ],
    },
    {
      name: "KPIs",
      components: ["OverviewCardBlock", "OverviewCardItem", "MetricIndicatorInline"],
      notes: [
        "A row of headline numbers: OverviewCardBlock with 2–4 OverviewCardItems of the same shape.",
        "MetricIndicatorInline's trend value is always shown as a percent: use it only for a percentage change. Write point or count changes in the subtext instead, e.g. MetricIndicatorInline(\"36\", \"−2 pts vs Q3\").",
      ],
    },
    {
      name: "Choosers",
      components: [
        "FollowUpBlock", "FollowUpItem", "Form", "FormControl", "Buttons", "Button",
        "Chips", "ChipItem", "OptionCards", "OptionCard", "RadioGroup", "RadioItem",
        "CheckBoxGroup", "CheckBoxItem", "Select", "SelectItem",
      ],
      notes: [
        "Use a chooser when you need the user to pick from known options before you can continue. Ask the question in text first.",
        "Every option must come from tool results or the conversation. Never invent options; if you don't know them, find them with tools or ask in text.",
        "Ask only what you need for the next step: at most 3 fields. Settle the rest with sensible defaults and say which you used.",
        "Pick one of a few options (2–6), each a full answer: FollowUpBlock of FollowUpItems; a click sends that item's text as the user's reply.",
        "Anything else (multiple picks, several fields, or more than 6 options): one Form(name, Buttons([Button(label)]), [controls]) with a FormControl per field and a single submit Button whose label says what happens, e.g. \"Build dashboard\". On submit the user's reply is the button label followed by each field name and the chosen values, so give fields readable names and option values readable text (value = label).",
        "Field choice: Chips for short labels; OptionCards when each option needs a subtitle (omit topContent); RadioGroup for one pick with descriptions; CheckBoxGroup for several picks with descriptions; Select for a long single-pick list.",
        "A chooser is the whole component: Stack([Card([CardHeader(...), chooser])]). Do not add choosers to data components, and never add follow-up suggestions after an answer.",
      ],
    },
  ],
});

const EXAMPLE = `root = Stack([card])
card = Card([header, kpis, tabs])
header = CardHeader("NPS by region", "Q3 2026, 1,284 responses")
kpis = OverviewCardBlock([kpiNps, kpiPromoters])
kpiNps = OverviewCardItem("nps", Text("text", "Overall NPS"), MetricIndicatorInline("38", "vs Q2", {direction: "up", value: 6}))
kpiPromoters = OverviewCardItem("promoters", Text("text", "Promoters"), MetricIndicatorInline("52%", "of respondents"))
tabs = Tabs([chartTab, tableTab])
chartTab = TabItem("chart", "Chart", [chart])
tableTab = TabItem("table", "Table", [table])
chart = BarChart(["APAC", "EMEA", "Americas"], [Series("NPS", [44, 35, 31])], "grouped", "Region", "NPS")
table = Table([Col("Region", ["APAC", "EMEA", "Americas"]), Col("NPS", [44, 35, 31], "number"), Col("Responses", [512, 438, 334], "number")])`;

const CHOOSER_EXAMPLE = `root = Stack([card])
card = Card([header, form])
header = CardHeader("Which surveys should the dashboard include?")
form = Form("dashboard", buttons, [surveysField])
surveysField = FormControl("Surveys", surveys)
surveys = Chips("surveys", "multiple", [s1, s2, s3])
s1 = ChipItem("Onboarding 2026", "Onboarding 2026")
s2 = ChipItem("Q3 Pulse", "Q3 Pulse")
s3 = ChipItem("Exit survey", "Exit survey")
buttons = Buttons([Button("Build dashboard", null, "primary")])`;

export const promptOptions: PromptOptions = {
  preamble: `## Interactive components
The chat renders a \`\`\`${FENCE} fenced code block as a live component, written in openui-lang (specified below). \
Everything outside the block is ordinary Markdown.

Use one in two cases:
- Data clearer shown than read (a trend, a comparison, a breakdown, a KPI summary, more than ~8 rows): write a \
short text summary of the key findings, then one \`\`\`${FENCE} block.
- A choice the user must make from known options: ask in text, then one \`\`\`${FENCE} chooser block.

Do not use one for prose, lists, simple answers or a single number. Most replies need no component.`,
  additionalRules: [
    "Use only real values from tool results or the user. Never invent, estimate or pad data; if data is missing, say so in text.",
    "Keep each component small: one Card, under ~40 statements, at most ~100 data points. Aggregate first.",
    "Keep the design minimal: a title, the one chart or table that answers the question, and KPI cards only when they add numbers the chart doesn't show. No decorative text, tags or callouts; use a Callout only for a real warning.",
    "Always wrap the program in a ```openui fence (the example above omits it). Use at most one component per reply, and never put a ``` fence inside the block.",
    "Buttons are only a Form's submit button. Never use @OpenUrl, and never add follow-up suggestions or buttons to data components.",
    "Label units and axes.",
  ],
  examples: [EXAMPLE, CHOOSER_EXAMPLE],
  bindings: false,
  toolCalls: false,
  builtinFunctions: false,
};
