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
