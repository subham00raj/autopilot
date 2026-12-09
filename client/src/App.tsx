import { AnimatePresence, MotionConfig, motion } from "motion/react";
import { Menu, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, type StreamHandlers, api, getUserId, resumeChat, setUserId, streamChat } from "./api";
import Composer from "./components/Composer";
import Conversation from "./components/Conversation";
import { Greeting, Suggestions } from "./components/EmptyState";
import Sidebar from "./components/Sidebar";
import Toast from "./components/Toast";
import { toTurns } from "./turns";
import type { Activity, Approval, ApprovalDecision, AssistantTurn, Session, Turn } from "./types";

function describe(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return "Not signed in. Start the API with AUTOPILOT_DEV_AUTH=1.";
    if (error.status === 404) return "That conversation no longer exists.";
    if (error.status === 409) return "A reply is still being written in this chat. Wait for it to finish.";
    if (error.status >= 500) return "The server hit an error. Please try again.";
    return error.message;
  }
  if (error instanceof TypeError) return "Can't reach the API. Is it running?";
  return error instanceof Error ? error.message : String(error);
}

const isAbort = (e: unknown) => e instanceof DOMException && e.name === "AbortError";

const COLLAPSED_KEY = "autopilot.sidebarCollapsed";

/** How many times to reconnect to a reply after the connection drops. */
const RECONNECT_TRIES = 6;

function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        reject(new DOMException("Aborted", "AbortError"));
      },
      { once: true },
    );
  });
}

/** The turns before the ``index``-th user message (0-based). */
function cutAtUserTurn(turns: Turn[], index: number): Turn[] {
  let seen = -1;
  for (let i = 0; i < turns.length; i++) {
    if (turns[i].kind === "user" && ++seen === index) return turns.slice(0, i);
  }
  return turns;
}

// Thinking ends when the answer starts (or the turn ends).
const stopThinking = (a: AssistantTurn): AssistantTurn =>
  a.thinkMs === undefined ? { ...a, thinkMs: Date.now() - (a.startedAt ?? Date.now()) } : a;

const APPROVAL_STATES: Approval["state"][] = ["approve", "deny", "always", "timeout", "cancelled"];

/** Set the approval of every tool step that ``match``es. */
const withApproval = (
  a: AssistantTurn,
  match: (approval: Approval | undefined) => boolean,
  update: (approval: Approval | undefined) => Approval,
): AssistantTurn => ({
  ...a,
  activity: a.activity.map<Activity>((x) =>
    x.kind === "tool" && match(x.step.approval)
      ? { kind: "tool", step: { ...x.step, approval: update(x.step.approval) } }
      : x,
  ),
});

let turnCounter = 0;

export default function App() {
  const [sessions, setSessions] = useState<Session[] | null>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [loadingTurns, setLoadingTurns] = useState(false);
  const [busy, setBusy] = useState(false);
  const [online, setOnline] = useState<boolean | null>(null);
  const [toolsDown, setToolsDown] = useState<string[]>([]);
  const [toast, setToast] = useState<string | null>(null);
  const [userId, setUser] = useState(getUserId);
  const [navOpen, setNavOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(COLLAPSED_KEY) === "1");
  const toggleCollapsed = () =>
    setCollapsed((c) => {
      localStorage.setItem(COLLAPSED_KEY, c ? "0" : "1");
      return !c;
    });
  // Changes when the user switches conversation, to replay the enter animation.
  const [viewKey, setViewKey] = useState(0);

  const abortRef = useRef<AbortController | null>(null);
  const viewingRef = useRef<string | null>(null);

  const notify = useCallback((error: unknown) => setToast(describe(error)), []);

  const refreshSessions = useCallback(async () => {
    try {
      setSessions(await api.listSessions());
    } catch (error) {
      setSessions((s) => s ?? []);
      notify(error);
    }
  }, [notify]);

  // API and tool (MCP server) status, checked now and every minute.
  const checkHealth = useCallback(async () => {
    try {
      const health = await api.health();
      setOnline(true);
      setToolsDown(
        Object.entries(health.mcp ?? {})
          .filter(([, s]) => !s.connected)
          .map(([name]) => name),
      );
    } catch {
      setOnline(false);
    }
  }, []);

  useEffect(() => {
    checkHealth();
    const timer = setInterval(checkHealth, 60_000);
    return () => clearInterval(timer);
  }, [checkHealth]);

  useEffect(() => {
    setSessions(null);
    refreshSessions();
  }, [refreshSessions, userId]);

  const patchTurn = (key: string, fn: (a: AssistantTurn) => AssistantTurn) =>
    setTurns((t) => {
      const last = t[t.length - 1];
      if (!last || last.kind !== "assistant" || last.key !== key) return t;
      return [...t.slice(0, -1), fn(last)];
    });

  /** Stop reading the reply here. It keeps running, and is saved, on the server. */
  const detach = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setBusy(false);
  };

  /** Stop the reply itself. */
  const stopReply = () => {
    if (!activeId) return detach();
    api.stopReply(activeId).catch(() => detach());
  };

  /** Answer an approval request. Its outcome arrives as an approval_result
   *  event; rejects (after a toast) so the card can be used again. */
  const decideApproval = async (approvalId: string, decision: ApprovalDecision) => {
    if (!activeId) return;
    try {
      await api.decideApproval(activeId, approvalId, decision);
    } catch (error) {
      setToast(
        error instanceof ApiError && error.status === 404
          ? "That request is no longer waiting for an answer."
          : describe(error),
      );
      throw error;
    }
  };

  const reload = async (id: string) => {
    const messages = await api.messages(id);
    if (viewingRef.current === id) setTurns(toTurns(messages));
  };

  /**
   * Read a reply's events into the conversation, reconnecting if the connection
   * drops. ``key`` is the assistant turn to fill; null attaches to a reply already
   * running (after a reload or switching back), whose turns are added on "start".
   */
  const followReply = async (
    sessionId: string,
    open: (on: StreamHandlers, signal: AbortSignal) => Promise<boolean>,
    key: string | null,
  ) => {
    const controller = new AbortController();
    abortRef.current = controller;
    let current = key;
    let lastId = 0;
    let finished = false;
    let reconnecting = false;
    // Text after a tool call starts a new paragraph.
    let afterTool = false;
    const patch = (fn: (a: AssistantTurn) => AssistantTurn) => current && patchTurn(current, fn);

    const on: StreamHandlers = {
      onId: (id) => {
        lastId = id;
        if (reconnecting) {
          reconnecting = false;
          patch((a) => ({ ...a, reconnecting: false }));
        }
      },
      onStart: (message) => {
        if (current) return;
        const n = ++turnCounter;
        const k = `live-a-${n}`;
        current = k;
        setBusy(true);
        setTurns((t) => [
          ...t,
          { kind: "user", key: `live-u-${n}`, text: message },
          { kind: "assistant", key: k, text: "", activity: [], startedAt: Date.now(), streaming: true },
        ]);
      },
      onText: (delta) => {
        const gap = afterTool;
        afterTool = false;
        patch((a) => ({
          ...stopThinking(a),
          text: gap && a.text ? `${a.text}\n\n${delta}` : a.text + delta,
        }));
      },
      onThinking: (title) =>
        patch((a) => {
          const last = a.activity.at(-1);
          if (!title.trim() || (last?.kind === "thought" && last.text === title)) return a;
          return { ...a, activity: [...a.activity, { kind: "thought", text: title }] };
        }),
      onToolCall: (call) => {
        afterTool = true;
        patch((a) => ({
          ...a,
          activity: [
            ...a.activity,
            { kind: "tool", step: { id: call.id, name: call.name, args: call.arguments, done: false } },
          ],
        }));
      },
      onToolResult: (callId, content, isError) =>
        patch((a) => ({
          ...a,
          activity: a.activity.map<Activity>((x) =>
            x.kind === "tool" && x.step.id === callId
              ? { kind: "tool", step: { ...x.step, result: content, done: true, failed: isError, retry: undefined } }
              : x,
          ),
        })),
      onToolRetry: (callId, attempt, attempts, reason) =>
        patch((a) => ({
          ...a,
          activity: a.activity.map<Activity>((x) =>
            x.kind === "tool" && x.step.id === callId
              ? { kind: "tool", step: { ...x.step, retry: { attempt, attempts, reason } } }
              : x,
          ),
        })),
      onApprovalRequest: (req) =>
        patch((a) => {
          const approval: Approval = { id: req.id, state: "pending", args: req.arguments };
          const known = a.activity.some((x) => x.kind === "tool" && x.step.id === req.tool_call_id);
          if (!known) {
            const step = { id: req.tool_call_id, name: req.name, args: req.arguments, done: false, approval };
            return { ...a, activity: [...a.activity, { kind: "tool", step }] };
          }
          return {
            ...a,
            activity: a.activity.map<Activity>((x) =>
              x.kind === "tool" && x.step.id === req.tool_call_id
                ? { kind: "tool", step: { ...x.step, approval } }
                : x,
            ),
          };
        }),
      onApprovalResult: (approvalId, decision) => {
        const state = APPROVAL_STATES.find((s) => s === decision) ?? "deny";
        patch((a) =>
          withApproval(
            a,
            (ap) => ap?.id === approvalId,
            (ap) => ({ ...ap!, state }),
          ),
        );
      },
      onDone: (output) => {
        finished = true;
        patch((a) => ({ ...a, text: a.text || output }));
      },
      onError: (message) => {
        finished = true;
        patch((a) => ({ ...a, error: message }));
      },
      onStopped: () => {
        finished = true;
      },
    };

    try {
      for (let attempt = 0; ; attempt++) {
        try {
          const found =
            attempt === 0
              ? await open(on, controller.signal)
              : await resumeChat(sessionId, lastId, on, controller.signal);
          if (!found) {
            // Gone from the server: it finished and was saved while we were away.
            if (attempt > 0) await reload(sessionId);
            return;
          }
          if (finished) return;
          // The stream ended without a final event: the connection dropped.
        } catch (error) {
          if (isAbort(error) || !(error instanceof TypeError)) throw error;
        }
        if (attempt + 1 >= RECONNECT_TRIES) {
          throw new Error("Lost the connection to the server. Reload the page to see the reply.");
        }
        reconnecting = true;
        patch((a) => ({ ...a, reconnecting: true }));
        await sleep(Math.min(1000 * 2 ** attempt, 8000), controller.signal);
      }
    } catch (error) {
      if (!isAbort(error)) {
        if (current) patch((a) => ({ ...a, error: describe(error) }));
        else notify(error);
      }
    } finally {
      patch((a) => ({
        ...stopThinking(a),
        streaming: false,
        reconnecting: false,
        activity: a.activity.map<Activity>((x) =>
          x.kind === "tool"
            ? {
                kind: "tool",
                step: {
                  ...x.step,
                  done: true,
                  approval:
                    x.step.approval?.state === "pending"
                      ? { ...x.step.approval, state: "cancelled" }
                      : x.step.approval,
                },
              }
            : x,
        ),
      }));
      if (abortRef.current === controller) {
        abortRef.current = null;
        setBusy(false);
      }
      if (current) refreshSessions();
    }
  };

  /** Send a message. ``replaceFromTurn`` first removes that user message and
   *  everything after it: edit (new text) or regenerate (same text). */
  const submit = async (text: string, replaceFromTurn: number | null = null) => {
    if (busy || !text.trim()) return;
    const n = ++turnCounter;
    const key = `live-a-${n}`;
    setTurns((t) => [
      ...(replaceFromTurn === null ? t : cutAtUserTurn(t, replaceFromTurn)),
      { kind: "user", key: `live-u-${n}`, text },
      { kind: "assistant", key, text: "", activity: [], startedAt: Date.now(), streaming: true },
    ]);
    setBusy(true);

    let id = activeId;
    if (!id) {
      try {
        const session = await api.createSession();
        id = session.id;
        viewingRef.current = id;
        setActiveId(id);
        setSessions((list) => [session, ...(list ?? [])]);
      } catch (error) {
        patchTurn(key, (a) => ({ ...a, streaming: false, thinkMs: 0, error: describe(error) }));
        setBusy(false);
        return;
      }
    }
    const sessionId = id;
    await followReply(
      sessionId,
      (on, signal) => streamChat(sessionId, text, on, signal, replaceFromTurn).then(() => true),
      key,
    );
  };

  const regenerate = () => {
    const users = turns.filter((t) => t.kind === "user");
    const last = users.at(-1);
    if (last) submit(last.text, users.length - 1);
  };

  const newChat = () => {
    detach();
    viewingRef.current = null;
    setActiveId(null);
    setTurns([]);
    setNavOpen(false);
    setViewKey((k) => k + 1);
  };

  const openSession = async (id: string) => {
    if (id === activeId && !loadingTurns) return setNavOpen(false);
    detach();
    viewingRef.current = id;
    setActiveId(id);
    setTurns([]);
    setViewKey((k) => k + 1);
    setLoadingTurns(true);
    setNavOpen(false);
    try {
      await reload(id);
    } catch (error) {
      if (viewingRef.current === id) notify(error);
      return;
    } finally {
      if (viewingRef.current === id) setLoadingTurns(false);
    }
    // A reply may still be running here (another tab, or before a reload).
    if (viewingRef.current === id) {
      followReply(id, (on, signal) => resumeChat(id, 0, on, signal), null);
    }
  };

  const renameSession = async (id: string, title: string) => {
    try {
      const updated = await api.renameSession(id, title);
      setSessions((list) => list?.map((s) => (s.id === id ? updated : s)) ?? null);
    } catch (error) {
      notify(error);
    }
  };

  const deleteSession = async (id: string) => {
    try {
      await api.deleteSession(id);
      setSessions((list) => list?.filter((s) => s.id !== id) ?? null);
      if (id === activeId) newChat();
    } catch (error) {
      notify(error);
    }
  };

  const changeUser = (id: string) => {
    setUserId(id);
    setUser(id);
    newChat();
  };

  const activeTitle = sessions?.find((s) => s.id === activeId)?.title;
  const empty = !activeId && turns.length === 0;

  return (
    <MotionConfig reducedMotion="user">
      <div className={`app ${collapsed ? "sidebar-collapsed" : ""}`}>
        <Sidebar
          sessions={sessions}
          activeId={activeId}
          userId={userId}
          online={online}
          open={navOpen}
          collapsed={collapsed}
          onToggleCollapsed={toggleCollapsed}
          onClose={() => setNavOpen(false)}
          onNew={newChat}
          onOpen={openSession}
          onRename={renameSession}
          onDelete={deleteSession}
          onUserId={changeUser}
        />

        <main className={`main ${empty ? "is-empty" : ""}`}>
          <header className="topbar">
            <button className="icon-btn only-mobile" onClick={() => setNavOpen(true)} aria-label="Open menu">
              <Menu size={18} />
            </button>
            <AnimatePresence mode="wait">
              {activeTitle && (
                <motion.h1
                  key={activeTitle}
                  className="topbar-title"
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  transition={{ duration: 0.2 }}
                >
                  {activeTitle}
                </motion.h1>
              )}
            </AnimatePresence>
          </header>

          <AnimatePresence mode="wait" initial={false}>
            {!empty && (
              <Conversation
                key={viewKey}
                turns={turns}
                loading={loadingTurns}
                busy={busy}
                onEdit={(index, text) => submit(text, index)}
                onRegenerate={regenerate}
                onDecide={decideApproval}
                onAsk={(text) => submit(text)}
              />
            )}
          </AnimatePresence>

          {/* A new chat centres the composer under the greeting; once the
              conversation starts it glides down to the bottom. */}
          <div className="dock">
            <AnimatePresence>{empty && <Greeting key="greeting" />}</AnimatePresence>
            <AnimatePresence initial={false}>
              {toolsDown.length > 0 && (
                <motion.p
                  className="notice"
                  role="status"
                  initial={{ opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: "auto" }}
                  exit={{ opacity: 0, height: 0 }}
                >
                  <TriangleAlert size={14} />
                  <span>
                    {toolsDown.join(", ")} {toolsDown.length === 1 ? "is" : "are"} unavailable right now, so
                    answers can't use {toolsDown.length === 1 ? "its" : "their"} tools or data.
                  </span>
                </motion.p>
              )}
            </AnimatePresence>
            {/* Questions from the assistant slide up from behind the composer. */}
            <div id="chooser-slot" className="chooser-slot" />
            <Composer busy={busy} onSend={submit} onStop={stopReply} />
            <AnimatePresence>{empty && <Suggestions key="suggestions" onPick={submit} />}</AnimatePresence>
          </div>
        </main>

        <Toast message={toast} onClose={() => setToast(null)} />
      </div>
    </MotionConfig>
  );
}
