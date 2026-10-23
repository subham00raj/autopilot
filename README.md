# Autopilot

A local-first assistant harness built on the existing Autopilot agent, tool registry,
provider adapters and middleware. Python **3.14+**, matching this repository.

## Five-minute quickstart

```bash
python -m pip install -e .
# With an existing Ollama installation:
ollama pull llama3.2
ollama serve  # only if Ollama is not already running
# In a second terminal:
autopilot chat --provider ollama --model llama3.2
```

The CLI prints a session ID. Resume it with `autopilot chat --session ID`.
Use `autopilot history` to list chats and `autopilot export ID --format markdown`
to export the active branch. Ctrl+C cancels an active response and returns to the prompt.
A second Ctrl+C at the prompt exits.

```bash
# LM Studio or llama.cpp: OpenAI-compatible chat completions endpoint
# Supply a model name loaded in your server:
autopilot chat --provider openai --model YOUR_MODEL --base-url http://127.0.0.1:1234/v1
# Hosted providers are opt-in. Read keys from environment; never pass keys as arguments.
export ANTHROPIC_API_KEY=your-key
autopilot chat --provider anthropic --model YOUR_MODEL
export OPENAI_API_KEY=your-key
autopilot chat --provider openai --model YOUR_MODEL --base-url https://api.openai.com/v1
```

Inside a conversation, `/model PROVIDER MODEL [BASE_URL]` switches models while
retaining history. `/new` starts a conversation; `/exit` exits. One-shot prompts:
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
Provider keys remain on the server and are read from your environment. A running model
server or configured hosted provider is required for actual responses.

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

Browser verification uses a **test-only deterministic provider** and never needs an API
key or installed model:

```bash
# After installing the Python dev dependencies and frontend packages:
cd autopilot/ui
npx playwright install chromium
npm test
npm run format:check
```

Playwright starts a fixture backend on `127.0.0.1:8876`. Desktop/mobile screenshots
and failure traces are written to `autopilot/ui/test-results/` and are not committed.
`PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` can point to an existing Chromium installation.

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
Thinking deltas are recorded in the event trace but not replayed across providers.

Unknown model capabilities are conservative. Set `native_tools = true` only when the
model supports them. The provider layer offers a validated XML-wrapped JSON fallback
for other models. The CLI executes tool calls through the permission engine.

## Current status: milestone 3

Working: typed events and messages, Ollama/OpenAI-compatible/Anthropic HTTP streams,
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

Tests use deterministic HTTP streams; a live model is not required. Live provider
connectivity, model quality and the <50 ms overhead target have not yet been benchmarked.
The inherited SDK modules are outside the new strict typing gate until migrated.
See [ARCHITECTURE.md](ARCHITECTURE.md) for the runtime contracts and roadmap.

<details>
<summary>Original Autopilot documentation</summary>

# 🚀 Autopilot

[![Python Version](https://img.shields.io/badge/python-%3E%3E%3D3.14-blue.svg)](https://www.python.org/)
[![LangChain](https://img.shields.io/badge/LangChain-1.3%2B-green.svg)](https://python.langchain.com/)
[![Playwright](https://img.shields.io/badge/Playwright-Async%2BStealth-orange.svg)](https://playwright.dev/)
[![Observability](https://img.shields.io/badge/Langfuse-Tracing-purple.svg)](https://langfuse.com/)

**Autopilot** is a powerful, browser-based autonomous AI agent framework. Designed to navigate web applications like a human, Autopilot leverages **Chrome DevTools Protocol (CDP)** accessibility trees, smart DOM compaction, and structured multi-LLM planning to break down high-level goals into atomic, measurable browser actions.

---

## ✨ Key Features

- **🧠 Multi-LLM Unified Inference Architecture**
  - Seamlessly switch between top-tier models: **OpenAI** (`gpt-4o`), **Anthropic** (`claude-sonnet-4`), and **Google Gemini** (`gemini-2.5-pro`).
  - Unified `LLM` wrapper supporting both synchronous (`invoke`) and asynchronous (`ainvoke`) execution with native Pydantic structured output validation (`with_structured_output`).
  - Built-in **Langfuse** observability callbacks for real-time tracing, debugging, and prompt monitoring.

- **🕸️ Smart CDP Accessibility Tree Compaction (`tools/browser/`)**
  - Uses Playwright and CDP (`Accessibility.getFullAXTree`) to capture complete page accessibility structures.
  - **Noise Pruning:** Automatically strips redundant wrappers (`InlineTextBox`, `presentation`, `generic`) while preserving semantic landmarks (`heading`, `table`, `form`, `main`).
  - **Interactive `@eN` References:** Assigns unique, lightweight `@e1`, `@e2`, ... tags to interactive elements (`button`, `link`, `textbox`, `searchbox`). Each reference maps directly to a `backendDOMNodeId`, enabling precise click and type actions via DOM resolution.
  - **List & Card Truncation:** Gracefully truncates massive repeated sibling elements (`max_children_per_node`) to keep LLM context windows clean without losing structural context.
  - **Stealth Browsing:** Integrated `playwright-stealth` prevents bot detection during automated navigation.

- **🤖 Autonomous Planning & State Tracking (`agent/`)**
  - **`PlannerAgent`:** Translates user goals into atomic, sequential browser execution plans with measurable success criteria.
  - **`AgentState`:** Pydantic-powered state tracking monitoring goal execution, current step index, page HTML, and completion status.

- **📋 Clean & Colorized Logging (`logger.py`)**
  - Automatic background logging to `logs/agentx.log`.
  - Optional color-coded console output toggled via environment variables (`CONSOLE_LOGS=true`).

---

## 📁 Project Structure

```text
autopilot/
├── agent/
│   ├── base.py                 # Base agent loop and planning prompts
│   ├── planner.py              # PlannerAgent breaking goals into atomic browser steps
│   └── state.py                # Pydantic AgentState definitions
├── llm/
│   ├── config.py               # Model and tracing configurations (OpenAI, Anthropic, Gemini)
│   ├── factory.py              # Provider instantiation factory
│   ├── model.py                # Unified LLM wrapper supporting structured Pydantic outputs
│   └── trace.py                # Langfuse observability integration
├── tools/
│   └── browser/
│       ├── control.py          # Playwright browser automation and CDP tree acquisition
│       └── sanitize.py         # AXTree compaction, filtering, and @eN reference mapping
├── logger.py                   # Dual file/console logging configuration
├── pyproject.toml              # Project metadata and dependencies (uv / pip)
└── README.md
```

---

## 🛠️ Installation & Setup

### Prerequisites
- **Python 3.14+**
- Chromium browser binaries for Playwright

### 1. Clone the Repository
```bash
git clone https://github.com/subham00raj/autopilot.git
cd autopilot
```

### 2. Install Dependencies
Using `uv` (recommended) or `pip`:
```bash
# Using uv
uv sync

# Or install Playwright & dependencies directly
pip install -r requirements.txt # or install from pyproject.toml
playwright install chromium
```

### 3. Configure Environment Variables
Create a `.env` file in the root directory with your API keys and configuration preferences:

```env
# --- LLM Provider API Keys ---
OPENAI_API_KEY="sk-..."
ANTHROPIC_API_KEY="sk-ant-..."
GEMINI_API_KEY="AIza..."

# --- Langfuse Tracing & Observability ---
LANGFUSE_PUBLIC_KEY="pk-lf-..."
LANGFUSE_SECRET_KEY="sk-lf-..."
LANGFUSE_HOST="https://cloud.langfuse.com"

# --- Browser & Logging Configuration ---
HEADLESS="true"          # Set to false to see browser window during execution
CONSOLE_LOGS="true"      # Set to true for colorized console logs
LOG_LEVEL="INFO"
```

---

## 🚀 Quick Start

### 1. Running LLM Inference with Structured Outputs
```python
from llm.model import LLM
from llm.config import Provider
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

# Define structured schema
class StepPlan(BaseModel):
    action: str
    target_ref: str
    reasoning: str

# Initialize LLM (Gemini, OpenAI, or Anthropic)
llm = LLM(provider=Provider.GEMINI)

response = llm.invoke(
    [HumanMessage(content="Click on the search bar and type 'AI Agent'")],
    schema=StepPlan
)
print(response)
```

### 2. Scraping & Compacting Page Accessibility Trees
```python
import asyncio
from tools.browser.control import scrape

async def main():
    # Scrape raw AXTree and receive compacted tree with element references
    raw_tree, compacted = await scrape("https://www.amazon.com")
    
    print("=== Compact Accessibility Tree ===")
    print(compacted["text"])
    
    print("\n=== Element References (backendDOMNodeId mapping) ===")
    print(compacted["refs"])

if __name__ == "__main__":
    asyncio.run(main())
```

---

## 📄 License

This project is open-source and available under the MIT License.

</details>
