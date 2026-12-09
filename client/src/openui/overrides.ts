/**
 * Replacements for a few OpenUI components, to fit the chat.
 *
 * Plain TypeScript (React.createElement, no JSX) so Node can load the library
 * when generating the prompt.
 */
import { createElement as h } from "react";
import { defineComponent, useFormName, useTriggerAction } from "@openuidev/react-lang";
import { BarChartCondensed, FollowUpBlock, FollowUpItem, PieChart as OpenUIPieChart } from "@openuidev/react-ui";
import { openuiLibrary } from "@openuidev/react-ui/genui-lib";

const base = openuiLibrary.components;

type Node = { type?: string; props?: Record<string, unknown> };
const nodes = (v: unknown): Node[] =>
  (Array.isArray(v) ? v : v == null ? [] : [v]).filter(
    (x): x is Node => typeof x === "object" && x !== null && (x as Node).type === "element",
  );

/** A Buttons row outside a Form becomes a pick-one list: the model used it as
 *  a "what next?" menu, which reads better as options than as action buttons.
 *  Inside a Form it stays the submit button. */
function ButtonsView(p: { props: { buttons?: unknown }; renderNode: (v: unknown) => unknown }) {
  const formName = useFormName();
  const triggerAction = useTriggerAction();
  if (formName) return h(base.Buttons.component as never, p as never);
  const labels = nodes(p.props.buttons)
    .map((b) => String(b.props?.label ?? "").trim())
    .filter(Boolean);
  if (!labels.length) return null;
  return h(
    FollowUpBlock,
    null,
    labels.map((label) => h(FollowUpItem, { key: label, text: label, onClick: () => triggerAction(label) })),
  );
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
