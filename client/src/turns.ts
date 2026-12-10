import type { ApiMessage, AssistantTurn, Part, Step, Turn } from "./types";

/**
 * Fold stored messages into what the UI shows: a user bubble per question,
 * then one reply holding, in order, the tool calls made and the text written
 * between them (an assistant message's text comes before its tool calls).
 */
export function toTurns(messages: ApiMessage[]): Turn[] {
  const turns: Turn[] = [];
  let reply: AssistantTurn | null = null;
  const byId = new Map<string, Step>();

  const current = (key: string): AssistantTurn => {
    if (!reply) {
      reply = { kind: "assistant", key, text: "", parts: [], streaming: false };
      turns.push(reply);
    }
    return reply;
  };

  for (const m of messages) {
    if (m.role === "user") {
      reply = null;
      turns.push({ kind: "user", key: `u-${m.id}`, text: m.content });
    } else if (m.role === "assistant") {
      const turn = current(`a-${m.id}`);
      const text = m.content.trim();
      if (text) {
        turn.parts.push({ kind: "text", text });
        turn.text = turn.text ? `${turn.text}\n\n${text}` : text;
      }
      for (const call of m.tool_calls) {
        const step: Step = { id: call.id, name: call.name, args: call.arguments, done: true };
        byId.set(call.id, step);
        const last: Part | undefined = turn.parts.at(-1);
        if (last?.kind === "steps") last.items.push({ kind: "tool", step });
        else turn.parts.push({ kind: "steps", items: [{ kind: "tool", step }] });
      }
    } else if (m.role === "tool" && m.tool_call_id) {
      const step = byId.get(m.tool_call_id);
      if (step) {
        step.result = m.content;
        step.failed = m.content.startsWith("Error executing tool");
      }
    }
  }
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
