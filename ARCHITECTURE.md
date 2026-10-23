# Autopilot architecture

The product and Python package are both named **Autopilot**. All application code
lives under `autopilot/`; the earlier separate LocalHarness package was removed.

## Packages

- `core/`: Pydantic messages, event envelopes, persisted streaming chat, SDK conversions.
- `providers/`: typed streaming interface, HTTP adapters, capability registry and fallback grammar.
- `llm/`: existing SDK adapters, serializers and legacy message APIs; retained for compatibility.
- `agent/`: existing SDK tool loop, retained for compatibility. The CLI uses `core.chat`.
- `tools/`: shared decorator/registry, built-in tools, descriptor-based filesystem access, policy and audit.
- `memory/`: SQLite conversations/events and existing memory lifecycle interfaces.
- `middleware/`: existing optional logging, metrics and tracing integrations.
- `cli/`: Typer renderer, model selection, resume and export.
- `settings.py`: layered local configuration, separate from legacy SDK environment configuration.

`sandbox/` provides the local process runner and a child-only resource setup program.
Later milestones add `server/`, Docker execution, `mcp/`, `skills/` and `ui/`.

## Sequence

```mermaid
sequenceDiagram
    participant R as CLI / UI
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
older parent; the CLI branch editor arrives with the UI milestone. Storage is local,
uses WAL and foreign keys, and does not store provider credentials.

The original SDK dataclasses remain available through `autopilot.llm.message`.
`core.compat` provides explicit conversion; persistence metadata belongs to the core
message and is not retained by a round trip through legacy SDK messages. Images are
represented but rejected by new HTTP adapters until managed upload resolution exists.
Native thinking is displayed only when returned by a provider; extended thinking
configuration and provider-specific opaque signatures remain future integration work.

## Milestones

1. Provider streams, CLI and SQLite.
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
background jobs belong to one CLI lifetime; `/new` and exit clean them up.

Token budgets use a byte-based estimate during streaming and reconcile reported usage;
cost budgets use reported costs or user-configured per-million-token rates. Neither
requires hardcoded provider pricing. Persistence redacts known secrets. Detected
instruction-like tool output marks the runtime as unable to mutate further; it does not
change the configured permission policy.
