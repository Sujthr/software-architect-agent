# Multi-Agent Software Architect Assistant

A production-grade multi-agent system that answers software architecture questions by running structured Perception → Memory → Decision → Action pipelines with optional MCP-based web research.

## Architecture

```
Query
  │
  ▼
┌──────────────┐
│  Perception  │  Extracts structured requirements via LLM (auto_route="perception")
└──────┬───────┘
       │  ExtractedRequirements
       ▼
┌──────────────┐
│    Memory    │  Searches state/memory.json for relevant past decisions
└──────┬───────┘
       │  MemoryContext
       ▼
┌──────────────┐
│   Decision   │  Produces ArchitectureDecision (auto_route="decision")
│  + MCP Loop  │  If confidence < 0.85: calls search_web for research
└──────┬───────┘
       │  ArchitectureDecision (confidence ≥ 0.85)
       ▼
┌──────────────┐
│    Action    │  Generates artifacts: API design, DB schema, deployment, risk
└──────┬───────┘
       │  List[ActionOutput]
       ▼
┌──────────────┐
│    Export    │  Saves markdown report to exports/
└──────────────┘
       │
       ▼
  Memory.save()   Persists decision for future queries
```

## Prerequisites

- Python 3.11+
- [uv](https://docs.astral.sh/uv/) package manager
- LLM Gateway V3 running on `http://localhost:8101`

## Setup

### 1. Install dependencies

```bash
uv sync
```

### 2. Configure environment

```bash
cp .env.example .env
# Edit .env with your settings
```

`.env` keys:
| Variable | Required | Description |
|----------|----------|-------------|
| `LLM_GATEWAY_V3_URL` | No | Gateway URL (default: `http://localhost:8101`) |
| `TAVILY_API_KEY` | No | Tavily search key (for MCP `search_tavily` tool) |

### 3. Start the LLM Gateway

```bash
cd llm_gatewayV3
python main.py
# Gateway starts on http://localhost:8101
```

### 4. (Optional) Install crawl4ai browser

```bash
uv run crawl4ai-setup
```

---

## Running the Agent

### Query A — REST API Design

```bash
uv run python agent6.py "Design a REST API for a user authentication and task management system"
```

Generates: API design with endpoints for users, authentication (JWT), tasks, and categories.

---

### Query B — Microservices Architecture

```bash
uv run python agent6.py "Design a microservices architecture for a scalable e-commerce platform with product catalog, orders, payments, and user management"
```

Generates: Microservices breakdown, API design, DB schema, deployment diagram, and risk assessment.

---

### Query C — Memory Accumulation (run in sequence)

**Run 1 — Store organizational preferences:**
```bash
uv run python agent6.py "Remember that our company uses PostgreSQL for all databases, deploys with Kubernetes, and requires JWT authentication for all services"
```

This stores company tech preferences in `state/memory.json`.

**Run 2 — Use stored preferences:**
```bash
uv run python agent6.py "Design a database schema for a blog platform with users, posts, comments and tags"
```

The second run automatically uses the stored PostgreSQL + JWT preferences from memory.

---

### Query D — Risk Assessment

```bash
uv run python agent6.py "Perform a comprehensive risk assessment for a healthcare patient records management system"
```

Generates: HIPAA compliance risks, security vulnerabilities, operational risks, and mitigations.

---

### Offline Mode (no MCP research)

Add `--no-mcp` to skip the MCP server and web research:

```bash
uv run python agent6.py "Design a REST API for task management" --no-mcp
```

---

## Output

Reports are saved to `exports/` as timestamped markdown files:
```
exports/
  20240522_143021_Design_a_REST_API_for_user_authentication.md
  20240522_143512_Design_a_microservices_architecture.md
```

Logs are written to `logs/agent.log` (DEBUG level) and the console (INFO level).

---

## File Structure

```
Software Architect Agent/
├── agent6.py           # Main agent loop + CLI
├── perception.py       # Requirements extraction layer
├── decision.py         # Architecture decision layer
├── action.py           # Artifact generation layer
├── memory.py           # Persistent memory (state/memory.json)
├── mcp_server.py       # MCP stdio server (search_web, search_tavily, crawl_url)
├── schemas.py          # All Pydantic v2 models
├── gateway.py          # LLM Gateway singleton wrapper
├── utils.py            # JSON extraction, timing helpers
├── logging_config.py   # Centralized logging setup
├── pyproject.toml      # uv project dependencies
├── .env.example        # Environment template
├── .gitignore
├── state/              # Persistent memory (gitignored)
│   └── memory.json
├── logs/               # Log files (gitignored)
│   └── agent.log
├── exports/            # Generated reports (gitignored)
└── llm_gatewayV3/      # LLM Gateway client
    └── client.py
```

---

## MCP Tools

The MCP server (`mcp_server.py`) exposes three research tools:

| Tool | Description | Requires |
|------|-------------|----------|
| `search_web` | DuckDuckGo search | `duckduckgo-search` |
| `search_tavily` | Tavily AI search | `TAVILY_API_KEY` |
| `crawl_url` | Web page crawling | `crawl4ai` |

The agent uses `search_web` automatically when decision confidence is below 85%.

---

## Design Decisions

- **No LangGraph/LangChain/CrewAI** — pure Python async with MCP for tool use
- **All layer boundaries use Pydantic v2 models** — no raw dicts between modules
- **LLM Gateway V3** — all LLM calls route through the gateway for provider management
- **Convergence loop** — iterates up to 6 times until confidence ≥ 85%
- **Memory persistence** — JSON file in `state/` survives across runs
- **Graceful degradation** — works without MCP, without memory, with gateway down (shows error)
