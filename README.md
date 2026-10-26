# Autopilot

A local-first assistant harness built on the existing Autopilot agent, tool registry,
the OpenAI adapter and middleware. Python **3.14+**, matching this repository.
Conversation storage, tools and UI run locally; prompts are sent to the configured OpenAI endpoint.

## Five-minute quickstart

```bash
uv sync --group dev
export OPENAI_API_KEY=your-key
uv run autopilot chat
```

Alternatively, install with Python 3.14+: `python -m pip install -e .`.
Credentials are read from the environment; never pass keys as command arguments.
The default endpoint is `https://api.openai.com/v1`. Set `AUTOPILOT_MODEL` or
`--model` to an OpenAI model available to your account.

The CLI prints a session ID. Resume it with `autopilot chat --session ID`.
Use `autopilot history` to list chats and `autopilot export ID --format markdown`
to export the active branch. Ctrl+C cancels an active response and returns to the prompt.
Inside a conversation, `/model MODEL [BASE_URL]` switches models while retaining
history. `/new` starts a conversation; `/exit` exits. One-shot prompts:
`autopilot chat "Say hello"`. `python -m autopilot` is also supported.

## Web workspace

```bash
npm install --prefix autopilot/ui
npm run build --prefix autopilot/ui
autopilot serve --workspace /path/to/project
```

Open the URL printed by `serve`. It includes a random access token in the fragment;
the UI removes the fragment immediately and keeps the token in session storage.
A bare URL shows a token entry form. The server binds only to `127.0.0.1`, defaults to
port **8765**, and chooses the next free port if needed. Keep this terminal running.
The OpenAI API key remains on the server and is read from your environment.
An API key and access to the selected OpenAI model are required for responses.

The workspace includes streaming Markdown, highlighted/copyable code, collapsible
thinking and tool calls, exact command/diff approvals, cancellation, model connection
controls, conversation search, JSON export and persistent light/dark themes. Editing
or regenerating creates a branch; the branch selector restores earlier histories.
Switching chats or refreshing reconnects to a running response, including a pending
approval. Closing a tab does not stop a run; use Stop to cancel it. Provider connection
changes apply to subsequent requests; persistent provider/permission settings arrive
in milestone 10. Permissions remain controlled by server configuration.

For frontend development, run `autopilot serve --port 8765` and
`npm run dev --prefix autopilot/ui` in another terminal. Vite proxies `/api` to that
backend; open its printed loopback URL and enter the backend token. The production
build is served by FastAPI and included in Python packages built after the UI build.
All frontend assets are local; no CDN fonts, remote images or analytics are loaded.
Raw HTML in Markdown is disabled and the server applies a restrictive CSP.

## Configuration and privacy

Copy [examples/config.toml](examples/config.toml) to `~/.autopilot/config.toml` or
`.harness/config.toml` in your workspace. Precedence: defaults, user file, workspace
file, `AUTOPILOT_*` environment variables, CLI options. Configuration uses a
`[harness]` table. The legacy SDK's `.env` configuration remains supported separately.

Chats and ordered event traces are stored in `~/.autopilot/history.sqlite3` by default.
Override with `--database PATH` or `AUTOPILOT_DATABASE`. These files contain conversation
content; keep them private. API credentials are read from the configured environment
variable and never included in trace events. The new CLI has no telemetry and sends
requests only to the configured provider. It does not activate legacy tracing middleware.
Thinking deltas are recorded in the event trace but not replayed as conversation text.

Native tool calling is enabled by default. Set `native_tools = false` for a model that
does not support tools. The provider layer offers a validated XML-wrapped JSON fallback
for other models. The CLI executes tool calls through the permission engine.

## Current status: milestone 3

Working: typed events and messages, OpenAI HTTP streams,
native tool-call normalization, capability-aware fallback, retry before first event,
SQLite persistence and branch storage, history/export, model switching and CLI cancellation.
Existing SDK APIs remain available; `autopilot.core.compat` converts their messages
into the persisted representation and back.

Also working: the iterative tool loop, file tools, bash with persistent cwd and managed
background jobs, approvals, permission rules, redacted JSONL audit, token/cost budgets,
parallel reads and subprocess cancellation.

Also working: the authenticated local FastAPI server and responsive React UI with SSE,
Markdown/code rendering, thinking blocks, tool cards, approvals, stop, export, model
switching, search by conversation title, dark/light themes and edit/regenerate branches.
The transcript is virtualized and tested with 520 messages.

Not implemented yet: context compaction, uploads, RAG, artifacts, MCP, skills and subagents. Existing SDK agent functionality is retained,
but is not a substitute for the planned permission-controlled runtime.

## Tools and approvals

```bash
autopilot chat --workspace /path/to/project --permissions ask
# Ask: "Create a Python script that fetches http://localhost:8000/data,
# run it, and fix any errors."
autopilot chat --workspace /path/to/project --permissions read_only
```

`ask` allows reads and asks before every write or execution. The terminal shows the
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
jobs return IDs and are killed on session exit or cancellation. Bash cwd persists within
the running CLI session, while environment assignments do not persist between calls.

The local runner uses POSIX/Linux process groups, memory limits, wall timeouts and
bounded output. It is **not a filesystem or network sandbox**: an approved shell command
runs with your host-user privileges. Docker isolation arrives in milestone 5. File reads
are bounded and timeout in worker threads; writes use bounded synchronous operations so
cancellation cannot leave a worker writing after the run reports it has stopped.

Audit records live at `~/.autopilot/audit.jsonl` (owner-only permissions). Known environment
secrets and common credential assignments are redacted from audit, persisted runtime
messages and event traces. Secrets are not inherited by subprocesses unless you explicitly
allow their environment-variable names. Tool content matching the injection heuristic
produces a warning and blocks further writes/exec for that CLI session; start `/new` after
reviewing the source. This is a conservative heuristic, not comprehensive injection detection.

Set `token_budget` for a per-run conservative token estimate, reconciled with provider usage.
Set `cost_budget_usd` plus your provider's `input_cost_per_million` and
`output_cost_per_million` for reported-token cost accounting. Unknown costs stop execution
before tools. Provider billing can exceed a limit while a request is in flight; this is
not a billing guarantee. Ctrl+C closes the active stream, kills managed processes and
persists cancelled tool results so the conversation remains resumable.

## Verification

```bash
uv sync --group dev
uv run pytest tests/test_autopilot_milestone1.py tests/test_autopilot_milestone2.py tests/test_autopilot_milestone3.py --cov=autopilot.core --cov=autopilot.tools --cov=autopilot.sandbox --cov-fail-under=80
uv run ruff check autopilot/core autopilot/providers autopilot/cli autopilot/tools autopilot/sandbox autopilot/server autopilot/settings.py autopilot/memory/store.py
uv run mypy
```

Tests use deterministic HTTP streams; an API key is not required. The UI is verified
with TypeScript checking and a production build. The <50 ms overhead target has not
yet been benchmarked.
The retained OpenAI SDK modules are outside the new strict typing gate until migrated.
See [ARCHITECTURE.md](ARCHITECTURE.md) for the runtime contracts and roadmap.
