# Autopilot

A local-first assistant harness built on the existing Autopilot agent, tool registry,
the OpenAI adapter and middleware. Python **3.14+**, matching this repository.
Conversation storage, tools and UI run locally; prompts are sent to the configured OpenAI endpoint.

## Five-minute quickstart

```bash
uv sync --group dev
npm install --prefix autopilot/ui
npm run build --prefix autopilot/ui
export OPENAI_API_KEY=your-key
uv run python -m autopilot.server
```

Alternatively, install with Python 3.14+: `python -m pip install -e .`, build the UI,
and launch with `python -m autopilot.server`. Autopilot is web-only; terminal chat
and console commands are not included.

Set `AUTOPILOT_MODEL` to an OpenAI model available to your account. For a reasoning model
(gpt-5 family, o-series) also set `AUTOPILOT_REASONING_EFFORT` (`none` to `xhigh`) and a larger
`AUTOPILOT_MAX_TOKENS` (it includes hidden reasoning); the composer's **Thinking** menu changes
the effort per message. On `api.openai.com` these models use the Responses API, the only OpenAI
API that combines reasoning with tools and streams reasoning summaries.
Use `AUTOPILOT_WORKSPACE=/path/to/project` to choose the tool workspace and
`AUTOPILOT_PORT=8765` to choose the server port. The default OpenAI endpoint is
`https://api.openai.com/v1`; keys are read from the environment.

## Web workspace

Open the URL printed on startup. The chat connects automatically, with no local
access token or sign-in screen. The server binds only to `127.0.0.1`, defaults to
port **8765**, and chooses the next free port if needed. Keep this terminal running.
The OpenAI API key remains on the server. Set `OPENAI_API_KEY` in the workspace
`.env` file or export it in the backend terminal. Exported environment variables take
precedence over `.env`; restart the backend after changing credentials.
An API key and access to the selected OpenAI model are required for responses.

While a response runs, the working verb is followed by a timer and an output token count that
climbs as the model writes (`Pondering (12s · ↓ 1.2k tokens)`). Each finished response ends
with a summary line: `✻ Worked for 6m 36s · 4 tool calls · ↓ 3.2k tokens · done 3:41 PM`.

The workspace includes streaming Markdown, highlighted/copyable code, collapsible
thinking and tool calls, exact command/diff approvals, cancellation, model connection
controls, conversation search, JSON export and persistent light/dark themes. Editing
or regenerating creates a branch; the branch selector restores earlier histories.
Switching chats or refreshing reconnects to a running response, including a pending
approval. Closing a tab does not stop a run; use Stop to cancel it. Provider connection
changes apply to subsequent requests; persistent provider/permission settings arrive
in milestone 10. Permissions remain controlled by server configuration.

For frontend development, run `python -m autopilot.server` and
`npm run dev --prefix autopilot/ui` in another terminal. Vite proxies `/api` to that
backend; open the Vite URL and the frontend connects automatically. The production
build is served by FastAPI and included in Python packages built after the UI build.
All frontend assets are local; no CDN fonts, remote images or analytics are loaded.
Raw HTML in Markdown is disabled and the server applies a restrictive CSP.

## Configuration and privacy

Copy [examples/config.toml](examples/config.toml) to `~/.autopilot/config.toml` or
`.harness/config.toml` in your workspace. Precedence: defaults, user file, workspace
file, `AUTOPILOT_*` environment variables. Configuration uses a
`[harness]` table. The backend also loads the workspace `.env` file without overriding exported environment variables.

Chats and ordered event traces are stored in `~/.autopilot/history.sqlite3` by default.
Override with `AUTOPILOT_DATABASE`. These files contain conversation
content; keep them private. API credentials are read from the configured environment
variable and never included in trace events. The web application has no telemetry and sends
requests only to the configured provider. It does not activate legacy tracing middleware.
Thinking deltas are recorded in the event trace but not replayed as conversation text.

Native tool calling is enabled by default. Set `native_tools = false` for a model that
does not support tools. The provider layer offers a validated XML-wrapped JSON fallback
for other models. The server executes tool calls through the permission engine.

## Current status: milestone 3

Working: typed events and messages, OpenAI HTTP streams,
native tool-call normalization, capability-aware fallback, retry before first event,
SQLite persistence and branch storage, history/export, model switching and cancellation.
Existing SDK APIs remain available; `autopilot.core.compat` converts their messages
into the persisted representation and back.

Also working: the iterative tool loop, file tools, bash with persistent cwd and managed
background jobs, approvals, permission rules, redacted JSONL audit, token/cost budgets,
parallel reads and subprocess cancellation.

Also working: the local FastAPI server and responsive React UI with SSE,
Markdown/code rendering, thinking blocks, tool cards, approvals, stop, export, model
switching, search by conversation title, dark/light themes and edit/regenerate branches.
The transcript is virtualized and tested with 520 messages. While a response is active,
the working indicator rotates through 200 verbs every 2.4 seconds and pauses on approvals.

Not implemented yet: context compaction, uploads, RAG, artifacts, skills and subagents. Existing SDK agent functionality is retained,
but is not a substitute for the planned permission-controlled runtime.

## Tools and approvals

Set `permission_mode` in `.harness/config.toml` or use an environment variable:

```bash
AUTOPILOT_WORKSPACE=/path/to/project AUTOPILOT_PERMISSION_MODE=ask python -m autopilot.server
```

`ask` allows reads and asks before every write or execution. The approval panel shows the
exact command arguments or full file diff; approval defaults to no. Changed files
require a fresh approval. `accept_edits` also allows file writes; execution still asks.
`auto` allows mutations only through configured allow rules, with deny rules taking
precedence. `read_only` blocks all writes/exec even if allow rules match. Compound shell
syntax is never auto-approved through a glob rule. Rule examples are in the sample config.
No approval callback means an approval-required call is denied.

Tools: `read_file`, `write_file`, `edit_file`, `list_dir`, `glob`, literal-text `grep`,
`bash`, `job_status`, `job_cancel`. Edits require one exact, nonempty match. File tools
reject traversal, symlinks, hard links, special files, `.env`, `.git`, permission config
and active transcript/audit files. Read batches run concurrently; mutations run in order
and are never retried automatically. Bash accepts `timeout` and `background`; background
jobs return IDs and are killed on server shutdown or conversation cancellation. Bash cwd persists within
the conversation runtime, while environment assignments do not persist between calls.

The local runner uses POSIX/Linux process groups, memory limits, wall timeouts and
bounded output. It is **not a filesystem or network sandbox**: an approved shell command
runs with your host-user privileges. Docker isolation arrives in milestone 5. File reads
are bounded and timeout in worker threads; writes use bounded synchronous operations so
cancellation cannot leave a worker writing after the run reports it has stopped.

Audit records live at `~/.autopilot/audit.jsonl` (owner-only permissions). Known environment
secrets and common credential assignments are redacted from audit, persisted runtime
messages and event traces. Secrets are not inherited by subprocesses unless you explicitly
allow their environment-variable names. Tool content matching the injection heuristic
produces a warning and blocks further writes/exec for that conversation; start a new conversation after
reviewing the source. This is a conservative heuristic, not comprehensive injection detection.

Set `token_budget` for a per-run conservative token estimate, reconciled with provider usage.
Set `cost_budget_usd` plus your provider's `input_cost_per_million` and
`output_cost_per_million` for reported-token cost accounting. Unknown costs stop execution
before tools. Provider billing can exceed a limit while a request is in flight; this is
not a billing guarantee. The Stop button closes the active stream, kills managed processes and
persists cancelled tool results so the conversation remains resumable.

## Verification

```bash
uv sync --group dev
uv run pytest tests/test_autopilot_milestone1.py tests/test_autopilot_milestone2.py tests/test_autopilot_milestone3.py --cov=autopilot.core --cov=autopilot.tools --cov=autopilot.sandbox --cov-fail-under=80
uv run ruff check autopilot/core autopilot/providers autopilot/tools autopilot/sandbox autopilot/server autopilot/settings.py autopilot/memory/store.py
uv run mypy
```

Tests use deterministic HTTP streams; an API key is not required. The UI is verified
with TypeScript checking and a production build. The <50 ms overhead target has not
yet been benchmarked.
The retained OpenAI SDK modules are outside the new strict typing gate until migrated.
See [ARCHITECTURE.md](ARCHITECTURE.md) for the runtime contracts and roadmap.

## Chatbot

`autopilot.chatbot` is a multi-user chatbot built on `Agent`. Every turn has:

- **MCP tools** from `mcp.json` (connected at startup; set `AUTOPILOT_MCP_CONFIG=` to disable),
- **built-in tools**: `calculator`, and `web_search` when `TAVILY_API_KEY` is set,
- **conversation memory**: the session's recent messages (whole turns, size-capped).

Tool calls from one model response run in parallel. MCP servers with more than 20 tools are loaded on demand: their tools are not
sent to the model until it finds them with `search_tools`, which keeps large servers such
as Xebo (~260 tools) out of every request. Set `"defer_loading": true` or `false` on a
server in `mcp.json` to force either behaviour; any `@tool(defer_loading=True)` works the same way.

```bash
AUTOPILOT_DEV_AUTH=1 python -m autopilot.chatbot serve   # HTTP API on 127.0.0.1:8000
```

HTTP API: `POST /v1/sessions`, `GET /v1/sessions`, `GET /v1/sessions/{id}/messages`,
`DELETE /v1/sessions/{id}`, `POST /v1/sessions/{id}/chat` (Server-Sent Events:
`thinking`, `text`, `tool_call`, `approval_request` / `approval_result`, `tool_result`,
`done` / `error`), `POST /v1/sessions/{id}/approvals/{approval_id}` (`{"decision":
"approve" | "deny" | "always"}`), `GET /healthz`.

### Interactive components (OpenUI)

When data is clearer shown than read, or the user must pick from known options, the
model adds a ```` ```openui ```` block to its reply, written in
[OpenUI](https://github.com/thesysdev/openui)'s openui-lang, and the client draws it as
a live component:

- **data**: KPI cards, bar, line, area and pie charts, tables and tabs;
- **choosers**: clickable options (`FollowUpBlock`), or a form of chips, option cards,
  radio buttons, checkboxes or a dropdown. Submitting sends the choice as the user's
  next message (the button label, then `field: values` lines). Only the latest reply's
  choosers work, once, and not while a reply is running.

The components the model may use are defined in `client/src/openui/library.ts`, which
drives both the client renderer and the prompt in `autopilot/chatbot/openui_prompt.md`
(about 4k tokens, sent with every request). After changing the library, regenerate
the prompt:

```bash
cd client && npm install && npm run openui:prompt
```

### Storage: PostgreSQL

Without `AUTOPILOT_DATABASE_URL`, memory lives in-process and is lost on restart. For
production, point it at PostgreSQL:

```bash
docker compose up -d     # local Postgres (development only)
export AUTOPILOT_DATABASE_URL=postgresql://autopilot:autopilot@localhost:5432/autopilot
```

Tables are created on startup (`chat_sessions`, `chat_messages`), guarded by
an advisory lock so several instances can start together. Run the contract tests
against a scratch database with `AUTOPILOT_TEST_DATABASE_URL=... pytest tests/test_memory_backends.py`
(it drops those tables first).

Production checklist:

- Use managed Postgres (Azure Database for PostgreSQL, RDS, Cloud SQL) with
  TLS (`?sslmode=verify-full`), encryption at rest, backups and point-in-time recovery.
- Run the app as an ordinary role, not a superuser: row-level security (each
  transaction sets `app.user_id`) is what isolates users inside the database, and
  superusers bypass it. Ideally a separate owner role runs migrations.
- Authenticate with JWTs: `AUTOPILOT_JWT_SECRET` (plus optional `AUTOPILOT_JWT_AUDIENCE`,
  `AUTOPILOT_JWT_ISSUER`); the `sub` claim is the user id. Never enable
  `AUTOPILOT_DEV_AUTH` in production.
- MCP tools that change data (not marked read-only) wait for the user: the web UI shows an
  approval card with the exact arguments (Deny / Allow once / Always allow in this chat).
  Unanswered requests are denied after `AUTOPILOT_APPROVAL_TIMEOUT` seconds. "Always allow"
  lasts for the session until the API restarts. `AUTOPILOT_ALLOW_WRITE_TOOLS=1` skips asking.

| Variable | Default | Purpose |
| --- | --- | --- |
| `AUTOPILOT_MODEL` | `gpt-5.5` | Chat model |
| `AUTOPILOT_DATABASE_URL` | unset (in-process) | Postgres DSN |
| `AUTOPILOT_MCP_CONFIG` | `mcp.json` | MCP servers file; empty disables |
| `AUTOPILOT_HISTORY_MESSAGES` / `AUTOPILOT_HISTORY_CHARS` | `40` / `60000` | Conversation window |
| `AUTOPILOT_SUMMARY` | `1` | Summarize older turns of long chats (all messages stay stored) |
| `AUTOPILOT_SUMMARY_TRIGGER_CHARS` / `AUTOPILOT_SUMMARY_KEEP_CHARS` | `40000` / `12000` | Summarize once the unsummarized messages pass this size (or `AUTOPILOT_HISTORY_MESSAGES` messages); keep about this much of the newest verbatim |
| `AUTOPILOT_SUMMARY_MODEL` | chat model | Model that writes the summaries |
| `AUTOPILOT_ALLOW_WRITE_TOOLS` | off | Allow non read-only MCP tools without asking |
| `AUTOPILOT_APPROVAL_TIMEOUT` | 300 | Seconds to wait for an approval before denying |
| `AUTOPILOT_TOOL_TIMEOUT` | 30 | Seconds each tool-call attempt may take |
| `AUTOPILOT_TOOL_RETRIES` | 1 | Extra attempts for read-only tools (tools that change data are never retried) |
| `AUTOPILOT_CORS_ORIGINS` | none | Comma-separated allowed origins |

