import type { ApiMessage, ApprovalDecision, Session, ToolCall } from "./types";

const USER_KEY = "autopilot.userId";

export const getUserId = (): string => localStorage.getItem(USER_KEY) || "local-user";
export const setUserId = (id: string): void => localStorage.setItem(USER_KEY, id);

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

function headers(): HeadersInit {
  // Dev auth: the API must run with AUTOPILOT_DEV_AUTH=1.
  return { "Content-Type": "application/json", "X-User-Id": getUserId() };
}

async function fail(res: Response): Promise<never> {
  let detail = res.statusText;
  try {
    const body = await res.json();
    if (typeof body?.detail === "string") detail = body.detail;
  } catch {
    /* not JSON */
  }
  throw new ApiError(res.status, detail || `Request failed (${res.status})`);
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(path, { ...init, headers: headers() });
  if (!res.ok) await fail(res);
  return (res.status === 204 ? undefined : await res.json()) as T;
}

export interface Health {
  status: string;
  mcp: Record<string, { connected: boolean; tools: number }>;
}

const sessionPath = (id: string) => `/v1/sessions/${encodeURIComponent(id)}`;

export const api = {
  health: () => request<Health>("/healthz"),
  listSessions: () => request<Session[]>("/v1/sessions?limit=100"),
  createSession: () => request<Session>("/v1/sessions", { method: "POST" }),
  renameSession: (id: string, title: string) =>
    request<Session>(sessionPath(id), { method: "PATCH", body: JSON.stringify({ title }) }),
  deleteSession: (id: string) => request<void>(sessionPath(id), { method: "DELETE" }),
  messages: (id: string) => request<ApiMessage[]>(`${sessionPath(id)}/messages?limit=500`),
  /** Stop the reply in progress (it keeps running on the server otherwise). */
  stopReply: (id: string) => request<void>(`${sessionPath(id)}/stop`, { method: "POST" }),
  /** Answer an approval request. 404 when it is no longer waiting. */
  decideApproval: (id: string, approvalId: string, decision: ApprovalDecision) =>
    request<void>(`${sessionPath(id)}/approvals/${encodeURIComponent(approvalId)}`, {
      method: "POST",
      body: JSON.stringify({ decision }),
    }),
};

export interface ApprovalRequest {
  id: string;
  tool_call_id: string;
  name: string;
  arguments: string;
}

export interface StreamHandlers {
  /** Every event's id, to reconnect from the last one received. */
  onId(id: number): void;
  /** The user message the reply answers (first event of every reply). */
  onStart(message: string): void;
  onText(delta: string): void;
  onThinking(title: string): void;
  onToolCall(call: ToolCall): void;
  onToolResult(toolCallId: string, content: string, isError: boolean): void;
  /** An attempt failed (e.g. no response in time) and the tool is being retried. */
  onToolRetry(toolCallId: string, attempt: number, attempts: number, reason: string): void;
  /** A tool call that changes data is waiting for the user. */
  onApprovalRequest(request: ApprovalRequest): void;
  /** How it was settled: approve, deny, always, timeout or cancelled. */
  onApprovalResult(approvalId: string, decision: string): void;
  onDone(output: string, status: string): void;
  onError(message: string): void;
  onStopped(): void;
}

/**
 * POST a message and read the reply's events. ``replaceFromTurn`` deletes that
 * user message (0-based) and everything after it first: edit or regenerate.
 * Resolves when the stream ends, which may be early if the connection dropped.
 */
export async function streamChat(
  sessionId: string,
  message: string,
  on: StreamHandlers,
  signal: AbortSignal,
  replaceFromTurn: number | null = null,
): Promise<void> {
  const res = await fetch(`${sessionPath(sessionId)}/chat`, {
    method: "POST",
    headers: headers(),
    body: JSON.stringify(
      replaceFromTurn === null ? { message } : { message, replace_from_turn: replaceFromTurn },
    ),
    signal,
  });
  if (!res.ok || !res.body) await fail(res);
  await readEvents(res.body!, on);
}

/**
 * Reconnect to the reply in progress, from after event ``after``. Resolves
 * false when there is nothing to resume (the reply finished and was saved).
 */
export async function resumeChat(
  sessionId: string,
  after: number,
  on: StreamHandlers,
  signal: AbortSignal,
): Promise<boolean> {
  const res = await fetch(`${sessionPath(sessionId)}/stream?after=${after}`, {
    headers: headers(),
    signal,
  });
  if (res.status === 204) return false;
  if (!res.ok || !res.body) await fail(res);
  await readEvents(res.body!, on);
  return true;
}

async function readEvents(body: ReadableStream<Uint8Array>, on: StreamHandlers): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    // stream: true keeps a multi-byte character split across chunks intact.
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let end: number;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      dispatch(buffer.slice(0, end), on);
      buffer = buffer.slice(end + 2);
    }
  }
}

function dispatch(frame: string, on: StreamHandlers): void {
  let event = "message";
  let id: number | null = null;
  const data: string[] = [];
  for (const line of frame.split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
    else if (line.startsWith("id:")) id = Number(line.slice(3).trim());
  }
  if (!data.length) return; // keep-alive comment
  const payload = JSON.parse(data.join("\n"));
  switch (event) {
    case "start":
      on.onStart(payload.message ?? "");
      break;
    case "text":
      on.onText(payload.delta ?? "");
      break;
    case "thinking":
      on.onThinking(payload.title ?? "");
      break;
    case "tool_call":
      on.onToolCall(payload as ToolCall);
      break;
    case "tool_result":
      on.onToolResult(payload.tool_call_id, payload.content ?? "", payload.is_error === true);
      break;
    case "tool_retry":
      on.onToolRetry(payload.tool_call_id, payload.attempt ?? 1, payload.attempts ?? 2, payload.reason ?? "");
      break;
    case "approval_request":
      on.onApprovalRequest(payload as ApprovalRequest);
      break;
    case "approval_result":
      on.onApprovalResult(payload.id, payload.decision ?? "deny");
      break;
    case "done":
      on.onDone(payload.output ?? "", payload.status ?? "");
      break;
    case "error":
      on.onError(payload.message ?? "Something went wrong.");
      break;
    case "stopped":
      on.onStopped();
      break;
  }
  // After handling, so a reconnect never skips an event that was not applied.
  if (id !== null && Number.isFinite(id)) on.onId(id);
}
