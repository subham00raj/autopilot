/** Shapes returned by the FastAPI chatbot API (autopilot/chatbot/api.py). */

export interface Session {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ToolCall {
  id: string;
  name: string;
  arguments: string;
}

export interface ApiMessage {
  id: number;
  role: "system" | "user" | "assistant" | "tool" | string;
  content: string;
  tool_calls: ToolCall[];
  tool_call_id: string | null;
  created_at: string;
}

export type ApprovalDecision = "approve" | "deny" | "always";

/** A tool call that changes data waits for the user to allow it. */
export interface Approval {
  id: string;
  /** pending until answered; timeout and cancelled count as denied. */
  state: "pending" | ApprovalDecision | "timeout" | "cancelled";
  /** The validated arguments the tool will run with (JSON). */
  args: string;
}

/** One tool call the assistant made during a turn. */
export interface Step {
  id: string;
  name: string;
  args: string;
  result?: string;
  done: boolean;
  approval?: Approval;
  /** The tool failed (error or no response in time). */
  failed?: boolean;
  /** Set while an attempt failed and another is coming. */
  retry?: { attempt: number; attempts: number; reason: string };
}

export type Activity = { kind: "thought"; text: string } | { kind: "tool"; step: Step };

/** A reply in the order it happened: groups of thoughts and tool calls, with
 *  the text written between them. */
export type Part =
  | {
      kind: "steps";
      items: Activity[];
      /** When this group started and ended, to time it (live replies only). */
      startedAt?: number;
      endedAt?: number;
    }
  | { kind: "text"; text: string };

export type Turn =
  | { kind: "user"; key: string; text: string }
  | {
      kind: "assistant";
      key: string;
      /** All the reply's text (for copying), also kept in order in ``parts``. */
      text: string;
      /** Step groups and text, in the order they happened. Thoughts are only
       *  streamed live; stored conversations have tool calls only. */
      parts: Part[];
      /** When the request was sent, to time the first group of steps. */
      startedAt?: number;
      streaming: boolean;
      /** The connection dropped and the reply is being picked up again. */
      reconnecting?: boolean;
      error?: string;
    };

export type AssistantTurn = Extract<Turn, { kind: "assistant" }>;
