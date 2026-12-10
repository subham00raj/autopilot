import type { Activity, AssistantTurn, Part, Step } from "./types";

type StepsPart = Extract<Part, { kind: "steps" }>;

/** Adds a thought or tool call: to the open group of steps, or a new group
 *  when text came last. The first group is timed from the request. */
export function addActivity(turn: AssistantTurn, item: Activity, now = Date.now()): AssistantTurn {
  const last = turn.parts.at(-1);
  if (last?.kind === "steps" && last.endedAt === undefined) {
    return { ...turn, parts: [...turn.parts.slice(0, -1), { ...last, items: [...last.items, item] }] };
  }
  const startedAt = turn.parts.length === 0 ? (turn.startedAt ?? now) : now;
  return { ...turn, parts: [...turn.parts, { kind: "steps", items: [item], startedAt }] };
}

/** Appends streamed text: to the text being written, or as a new run of
 *  text after a group of steps (which ends that group). */
export function addText(turn: AssistantTurn, delta: string, now = Date.now()): AssistantTurn {
  const closed = closeSteps(turn, now);
  const last = closed.parts.at(-1);
  const newRun = last?.kind !== "text";
  const parts: Part[] = newRun
    ? [...closed.parts, { kind: "text", text: delta }]
    : [...closed.parts.slice(0, -1), { kind: "text", text: last.text + delta }];
  const text = newRun && closed.text ? `${closed.text}\n\n${delta}` : closed.text + delta;
  return { ...closed, parts, text };
}

/** Ends the open group of steps, if any (text started, or the reply ended). */
export function closeSteps(turn: AssistantTurn, now = Date.now()): AssistantTurn {
  const last = turn.parts.at(-1);
  if (last?.kind !== "steps" || last.endedAt !== undefined) return turn;
  return { ...turn, parts: [...turn.parts.slice(0, -1), { ...last, endedAt: now }] };
}

/** Updates every tool step for which ``update`` returns a new step. */
export function mapSteps(turn: AssistantTurn, update: (step: Step) => Step | undefined): AssistantTurn {
  let changed = false;
  const parts = turn.parts.map((part) => {
    if (part.kind !== "steps") return part;
    const items = part.items.map<Activity>((item) => {
      if (item.kind !== "tool") return item;
      const next = update(item.step);
      if (!next || next === item.step) return item;
      changed = true;
      return { kind: "tool", step: next };
    });
    return { ...part, items };
  });
  return changed ? { ...turn, parts } : turn;
}

/** Every tool step of the reply, in order. */
export function allSteps(turn: AssistantTurn): Step[] {
  return turn.parts.flatMap((part) =>
    part.kind === "steps" ? part.items.flatMap((item) => (item.kind === "tool" ? [item.step] : [])) : [],
  );
}

/** The last thought of the open group of steps, to skip repeats. */
export function lastThought(turn: AssistantTurn): string | undefined {
  const last = turn.parts.at(-1);
  if (last?.kind !== "steps") return undefined;
  const item = last.items.at(-1);
  return item?.kind === "thought" ? item.text : undefined;
}

export type { StepsPart };
