# Autopilot architecture

The product and Python package are both named **Autopilot**. All application code
lives under `autopilot/`; the earlier separate LocalHarness package was removed.

## Packages

- `core/`: Pydantic messages, event envelopes, persisted streaming chat, SDK conversions.
- `providers/`: typed streaming interface, the OpenAI HTTP adapter, capability registry and fallback grammar.
- `llm/`: the OpenAI SDK adapter, serializer and legacy message APIs; retained for compatibility.
- `agent/`: existing SDK tool loop, retained for compatibility. The web server uses `core.chat`.
- `tools/`: shared decorator/registry, built-in tools, descriptor-based filesystem access, policy and audit.
- `memory/`: SQLite conversations/events and existing memory lifecycle interfaces.
- `middleware/`: existing optional logging, metrics and tracing integrations.
- `settings.py`: layered local configuration, separate from legacy SDK environment configuration.

`sandbox/` provides the local process runner and a child-only resource setup program.
`server/` exposes the authenticated API and serves the React application in `ui/dist`.
Later milestones add Docker execution, `mcp/` and `skills/`.

## Sequence

```mermaid
sequenceDiagram
    participant R as Web UI
    participant C as Core runtime
    participant S as SQLite
    participant P as Provider
    participant G as Permission gate
    participant T as Tool runner
    R->>C: User message + model selection
    C->>S: Persist user message, start event
    C->>P: stream(history, tools, system, params)
    loop Provider stream
        P-->>C: Typed deltas / usage / tool calls
        C->>S: Ordered event envelope
        C-->>R: Same envelope
    end
    C->>S: Commit complete assistant message
    opt Tool calls
        C->>G: Validate call + exact approval request
        G-->>R: Request approval if required
        R-->>G: Typed approval command
        G->>T: Execute authorized call
        T-->>C: Untrusted result or structured error
        C->>S: Persist tool results
        C->>P: Continue with results
    end
    C-->>R: run_finished
```

A provider `stop` ends one response. `run_finished` ends the whole run.
Event envelopes carry schema version, run/session IDs and per-run sequence numbers.
Only complete assistant responses enter resumable history; incomplete text remains in
trace events. Cancellation propagates through HTTPX to close the active stream and
records a cancelled terminal event. HTTP requests are retried with exponential backoff
only before the first event, avoiding duplicated visible output.

SQLite stores messages as validated JSON, parent relationships, active session heads
and event envelopes. Editing/regenerating can create a branch by appending from an
older parent; the UI can select earlier branch heads. Storage is local,
uses WAL and foreign keys, and does not store provider credentials.

The original SDK dataclasses remain available through `autopilot.llm.message`.
`core.compat` provides explicit conversion; persistence metadata belongs to the core
message and is not retained by a round trip through legacy SDK messages. Images are
represented but rejected by new HTTP adapters until managed upload resolution exists.
Native thinking is displayed only when returned by a provider; extended thinking
configuration and provider-specific opaque signatures remain future integration work.

## Milestones

1. Provider streams and SQLite.
2. Permission-controlled tool loop, workspace tools, subprocess cancellation and audit.
3. Authenticated local FastAPI, SSE and React UI.
4. Context accounting, prompt builder and compaction.
5. Web tools, Docker Python runner and extraction.
6. Memory management, projects and hybrid RAG.
7. Versioned sandboxed artifacts.
8. MCP transports, skills, hooks and slash commands.
9. Isolated subagents, approved plans and todos.
10. Settings, doctor, packaging and end-to-end polish.

## Milestone 2 execution boundary

The core loop advertises definitions from an isolated instance of the existing
`ToolRegistry`. Calls are schema-validated with unknown parameters rejected, normalized
against the workspace, checked by host-owned policy, then approved if required. Every
request/attempt/result (including denials and cancellation) has an audit record. A
failed audit write stops execution. Tool failures are model-visible results. Only
all-read batches are concurrent; writes and commands execute sequentially.

Approval is an injected async callback after an `approval_requested` event; renderers
never modify policy based on model output. The future server can resolve callbacks via
an authenticated command endpoint. Before applying an approved edit, the runtime checks
that the file still matches its preview. Descriptor-relative, no-follow opens protect
file-tool paths. Local bash is deliberately distinguished from filesystem confinement:
it has host-user privileges and requires approval unless an explicit rule allows it.

Process groups carry a wall timeout and bounded draining output buffers. A separate
child configures POSIX resource limits and execs bash, avoiding unsafe parent pre-exec
callbacks when read tools use threads. Cancellation kills process groups, closes streams,
finishes pending tool messages with errors and records the cancelled run. Managed
background jobs belong to a conversation runtime and are cleaned up on cancellation or server shutdown.

Token budgets use a byte-based estimate during streaming and reconcile reported usage;
cost budgets use reported costs or user-configured per-million-token rates. Neither
requires hardcoded provider pricing. Persistence redacts known secrets. Detected
instruction-like tool output marks the runtime as unable to mutate further; it does not
change the configured permission policy.

## Milestone 3 server and UI

`Sessions` owns the SQLite store, per-session tool runtimes and independent asyncio run
tasks. One response may run per conversation; different conversations may run in parallel.
The core accepts an optional run ID so the API can return it before the first event.
Tool approvals await futures owned by the server, resolved only by authenticated POSTs.
Disconnecting an SSE reader does not cancel the task. The stop endpoint cancels it and
awaits core cleanup before returning. Shutdown cancels active tasks and closes runtimes.

SSE reads persisted ordered envelopes, supports `Last-Event-ID` and an `after` cursor,
and wakes all waiting readers without sharing mutable consumer cursors. The React
client authenticates streaming fetches, deduplicates event IDs and reconnects from its
cursor. Refresh restores messages, traces, active runs and pending approvals.
Edit/regenerate changes the active branch head and starts a new user/assistant branch;
old leaf heads remain selectable. Branch edits are rejected during active runs.

The server's random token lives only in memory and the browser's session storage. Its
initial URL uses a fragment, never a query parameter or access log. Origin and Host
checks prevent foreign-page access and DNS rebinding; no CORS wildcard is installed.
Only bundled static assets are public; every API route requires bearer authentication.
CSP forbids remote assets, scripts, frames and network connections. Provider URLs are
explicit authenticated user selections and provider keys never leave the backend.

The React UI uses a virtualized, measured message list with overscan. Markdown rendering
skips raw HTML and remote images; code highlighting escapes source. Lucide supplies
icons, Tailwind supplies the styling toolchain, and all type/layout assets are local.
The npm build performs TypeScript checking and creates the bundle served by FastAPI.
API tests cover authentication, streaming replay, approvals, subprocess cancellation,
branches, model selection and request validation. The frontend is checked with
TypeScript, Prettier and a production build.

## Web-only launch and activity labels

`python -m autopilot.server` starts the loopback web server. There is no terminal
chat client or installed console entry point. Workspace, model, database, permissions
and provider options come from layered configuration and environment variables;
`AUTOPILOT_PORT` selects the listening port, with fallback to the next available port.

The frontend owns the activity verb list and rotation timer. Each run starts at a
random list position, advances every 2.4 seconds and shares one label between the
live assistant message and status bar. Timers stop on cancellation/completion and
pause during approval. Reduced-motion preferences disable spinner animation.
