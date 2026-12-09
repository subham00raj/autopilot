import type { Activity, ApiMessage, AssistantTurn, Step, Turn } from "./types";

/**
 * Fold stored messages into what the UI shows: user bubbles, and assistant
 * replies that carry the tool calls made on the way to them.
 */
export function toTurns(messages: ApiMessage[]): Turn[] {
  const turns: Turn[] = [];
  let pending: Activity[] = [];
  const byId = new Map<string, Step>();

  const flush = (key: string, text: string) => {
    const turn: AssistantTurn = { kind: "assistant", key, text, activity: pending, streaming: false };
    turns.push(turn);
    pending = [];
  };

  for (const m of messages) {
    if (m.role === "user") {
      if (pending.length) flush(`a-${m.id}-steps`, "");
      turns.push({ kind: "user", key: `u-${m.id}`, text: m.content });
    } else if (m.role === "assistant") {
      for (const call of m.tool_calls) {
        const step: Step = { id: call.id, name: call.name, args: call.arguments, done: true };
        byId.set(call.id, step);
        pending.push({ kind: "tool", step });
      }
      if (m.content.trim()) flush(`a-${m.id}`, m.content);
    } else if (m.role === "tool" && m.tool_call_id) {
      const step = byId.get(m.tool_call_id);
      if (step) {
        step.result = m.content;
        step.failed = m.content.startsWith("Error executing tool");
      }
    }
  }
  if (pending.length) flush("a-tail", "");
  return turns;
}

/** Indented JSON, or the text unchanged when it is not JSON. */
export function prettyJson(json: string): string {
  try {
    return JSON.stringify(JSON.parse(json), null, 2);
  } catch {
    return json;
  }
}

/** "server__search_docs" → "server"; no prefix → undefined. */
export function toolServer(name: string): string | undefined {
  return name.includes("__") ? name.split("__")[0] : undefined;
}

/** "get_weather" → "Get weather"; "server__search_docs" → "Search docs". */
export function prettyToolName(name: string): string {
  const base = name.includes("__") ? name.split("__").pop()! : name;
  const words = base.replace(/[_-]+/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function relativeTime(iso: string): string {
  const seconds = (Date.now() - new Date(iso).getTime()) / 1000;
  if (seconds < 60) return "Just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 7) return `${days}d ago`;
  return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}
