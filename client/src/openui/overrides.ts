/**
 * Replacements for a few OpenUI components, to fit the chat.
 *
 * Plain TypeScript (React.createElement, no JSX) so Node can load the library
 * when generating the prompt.
 */
import { Fragment, createElement as h, useContext } from "react";
import { z } from "zod";
import { defineComponent, useFormName } from "@openuidev/react-lang";
import { BarChartCondensed, PieChart as OpenUIPieChart } from "@openuidev/react-ui";
import { openuiLibrary } from "@openuidev/react-ui/genui-lib";
import { AskContext } from "./ask.ts";

const base = openuiLibrary.components;

type Node = { type?: string; props?: Record<string, unknown> };
const nodes = (v: unknown): Node[] =>
  (Array.isArray(v) ? v : v == null ? [] : [v]).filter(
    (x): x is Node => typeof x === "object" && x !== null && (x as Node).type === "element",
  );

/** Shows a question's options in the tray above the composer. The message
 *  itself shows nothing while the tray is up, then the question as a quiet
 *  line, so the conversation still reads in order. */
function useAskTray(question: string, options: string[], multiple: boolean) {
  const ask = useContext(AskContext);
  if (!ask || !options.length) return null;
  return h(
    Fragment,
    null,
    h(ask.Tray, { question, options, multiple, open: ask.open, onAnswer: ask.answer, onDismiss: ask.dismiss }),
    !ask.open && question ? h("p", { className: "ask-record" }, question) : null,
  );
}

const labelsOf = (v: unknown) => [
  ...new Set((Array.isArray(v) ? v : []).map((o) => String(o ?? "").trim()).filter(Boolean)),
];

function AskUserView({ props }: { props: { question?: unknown; options?: unknown; multiple?: unknown } }) {
  return useAskTray(String(props.question ?? "").trim(), labelsOf(props.options), props.multiple === true);
}

export const AskUser = defineComponent({
  name: "AskUser",
  props: z.object({
    question: z.string(),
    options: z.array(z.string()),
    multiple: z.boolean().optional(),
  }),
  description:
    "Asks the user one question with known options, shown above the input box as clickable rows plus a free-text row",
  component: AskUserView as never,
});

/** A Buttons row outside a Form was the model's "what next?" menu: it goes to
 *  the tray as options. Inside a Form it stays the submit button. */
function ButtonsView(p: { props: { buttons?: unknown }; renderNode: (v: unknown) => unknown }) {
  const formName = useFormName();
  const labels = labelsOf(nodes(p.props.buttons).map((b) => b.props?.label));
  const tray = useAskTray("", labels, false);
  return formName ? h(base.Buttons.component as never, p as never) : tray;
}

export const Buttons = defineComponent({
  name: "Buttons",
  props: base.Buttons.props,
  description: base.Buttons.description,
  component: ButtonsView as never,
});

/** Labels plus Series nodes → chart rows ({ category, [series]: value }). */
function chartRows(labels: unknown, series: unknown) {
  const cats = Array.isArray(labels) ? labels.map(String) : [];
  const rows = nodes(series);
  return cats.map((category, i) => {
    const row: Record<string, string | number | null> = { category };
    for (const s of rows) {
      const name = s.props?.category;
      const values = s.props?.values;
      if (typeof name === "string" && Array.isArray(values) && i < values.length) {
        const n = Number(values[i]);
        row[name] = values[i] == null || !Number.isFinite(n) ? null : n;
      }
    }
    return row;
  });
}

/** Solid, wider bars (OpenUI caps them at 16px and draws a line inside each). */
export const BarChart = defineComponent({
  name: "BarChart",
  props: base.BarChart.props,
  description: base.BarChart.description,
  component: (({ props }: { props: Record<string, unknown> }) => {
    const data = chartRows(props.labels, props.series);
    if (!data.length) return null;
    return h(BarChartCondensed as never, {
      data,
      categoryKey: "category",
      variant: props.variant,
      xAxisLabel: props.xLabel,
      yAxisLabel: props.yLabel,
      height: props.height,
      maxBarWidth: 40,
      barRadius: 4,
      internalLine: false,
      isAnimationActive: false,
    });
  }) as never,
});

/** Always a solid pie with hairline gaps: OpenUI's donut draws a thin coloured
 *  band around a large pale disc, which reads as empty. */
export const PieChart = defineComponent({
  name: "PieChart",
  props: base.PieChart.props,
  description: "Circular slices for parts of a whole",
  component: (({ props }: { props: Record<string, unknown> }) => {
    const labels = Array.isArray(props.labels) ? props.labels.map(String) : [];
    const values = Array.isArray(props.values) ? props.values : [];
    if (!labels.length || !values.length) return null;
    const data = labels.map((category, i) => ({
      category,
      value: typeof values[i] === "number" ? values[i] : 0,
    }));
    return h(OpenUIPieChart as never, {
      data,
      categoryKey: "category",
      dataKey: "value",
      variant: "pie",
      appearance: props.appearance ?? "circular",
      paddingAngle: 1,
      isAnimationActive: false,
    });
  }) as never,
});

/** Components big enough that a row of them must wrap into a grid. */
const PANELS = new Set([
  "Card", "Table", "Tabs", "BarChart", "HorizontalBarChart", "LineChart", "AreaChart", "PieChart", "RadialChart",
]);

const GAPS: Record<string, string> = {
  none: "0", xs: "4px", s: "8px", m: "16px", l: "24px", xl: "32px", "2xl": "48px",
};

/** A row of charts or cards becomes a two-column grid (one column when
 *  narrow), so four charts read as 2×2 instead of four squeezed side by side.
 *  Other stacks behave as in OpenUI. */
function StackView(p: { props: Record<string, unknown>; renderNode: (v: unknown) => unknown }) {
  const { props, renderNode } = p;
  const children = nodes(props.children) as (Node & { typeName?: string })[];
  const panels = props.direction === "row" && children.length > 1 && children.some((c) => PANELS.has(c.typeName ?? ""));
  if (!panels) return h(base.Stack.component as never, p as never);
  return h(
    "div",
    { className: "openui-grid", style: { gap: GAPS[String(props.gap ?? "m")] ?? GAPS.m } },
    renderNode(props.children) as never,
  );
}

export const Stack = defineComponent({
  name: "Stack",
  props: base.Stack.props,
  description: base.Stack.description,
  component: StackView as never,
});

// ---- Links: never shown as raw URLs, always as a button ----

const URL_RE = /^https?:\/\/\S+$/i;
const MD_LINK_RE = /^\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)$/i;

/** A cell value that is a link: a bare URL or a Markdown [label](url). */
function linkOf(value: unknown): { label: string; url: string } | null {
  if (typeof value !== "string") return null;
  const text = value.trim();
  const md = MD_LINK_RE.exec(text);
  if (md) return { label: md[1].trim(), url: md[2] };
  return URL_RE.test(text) ? { label: "Open", url: text } : null;
}

function linkButton(label: string, url: string) {
  if (!/^https?:\/\//i.test(url)) return h("span", null, label);
  return h(
    "a",
    { className: "openui-link-button", href: url, target: "_blank", rel: "noopener noreferrer" },
    label || "Open",
    h("span", { className: "openui-link-button__icon", "aria-hidden": true }, "↗"),
  );
}

export const LinkButton = defineComponent({
  name: "LinkButton",
  props: z.object({ label: z.string(), url: z.string() }),
  description: "A button that opens a URL in a new tab; the only way to show a link",
  component: (({ props }: { props: { label?: unknown; url?: unknown } }) =>
    linkButton(String(props.label ?? "Open"), String(props.url ?? ""))) as never,
});

/** Table cells that hold a link become LinkButtons. */
function TableView(p: { props: { columns?: unknown }; renderNode: (v: unknown) => unknown }) {
  const columns = Array.isArray(p.props.columns) ? p.props.columns : [];
  const fixed = columns.map((col) => {
    const c = col as Node | null;
    if (!c?.props) return col;
    const data = Array.isArray(c.props.data) ? c.props.data : c.props.data == null ? [] : [c.props.data];
    return {
      ...c,
      props: {
        ...c.props,
        data: data.map((cell) => {
          const link = linkOf(cell);
          return link ? { type: "element", typeName: "LinkButton", props: link } : cell;
        }),
      },
    };
  });
  return h(base.Table.component as never, { ...p, props: { ...p.props, columns: fixed } } as never);
}

export const Table = defineComponent({
  name: "Table",
  props: base.Table.props,
  description: base.Table.description,
  component: TableView as never,
});

/** Bare URLs in text become [Open](url), which the CSS draws as a button. */
const BARE_URL_RE = /(?<!\]\()(?<![<(])\bhttps?:\/\/[^\s)>\]]+/gi;

function TextContentView(p: { props: { text?: unknown } }) {
  const text = p.props.text == null ? "" : String(p.props.text);
  const fixed = text.replace(BARE_URL_RE, (url) => `[Open](${url})`);
  return h(base.TextContent.component as never, { ...p, props: { ...p.props, text: fixed } } as never);
}

export const TextContent = defineComponent({
  name: "TextContent",
  props: base.TextContent.props,
  description: base.TextContent.description,
  component: TextContentView as never,
});
