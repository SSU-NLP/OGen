<p align="center">
  <h1 align="center">OGen</h1>
  <p align="center"><b>Ontology-Grounded Generative UI Engine</b></p>
  <p align="center">
    A conversational system that generates design-system-compliant UIs by reasoning over a Knowledge Graph
  </p>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.11+-blue?logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/TypeScript-5.9-blue?logo=typescript&logoColor=white" alt="TypeScript" />
  <img src="https://img.shields.io/badge/Svelte-5-orange?logo=svelte&logoColor=white" alt="Svelte" />
  <img src="https://img.shields.io/badge/FastAPI-green?logo=fastapi&logoColor=white" alt="FastAPI" />
  <a href="https://creativecommons.org/licenses/by-nc-sa/4.0/"><img src="https://img.shields.io/badge/License-CC%20BY--NC--SA%204.0-lightgrey" alt="License: CC BY-NC-SA 4.0"></a>
</p>

---

## Overview

Free-form LLM UI generation suffers from **design-system violations** (hallucinated components) and **ignorance of inter-component relationships**.

**OGen** structures an enterprise design system as an **RDF/TTL ontology** (a Knowledge Graph) and generates UIs through a KG-grounded, closed-world pipeline: the **ontology deterministically resolves structure**, while a **small model only fills in content** within a closed set of registered components. By construction, every generated node is either a registered design-system component or an explicit fallback, so specifications stay renderable on the actual component registry.

## System Architecture

![System Architecture](./assets/architecture.png)

## Key Features

| Feature | Description |
|---------|-------------|
| 🧠 **KG-Grounded Pipeline** | Closed-world multi-stage synthesis: request analysis → multi-seed retrieval → composition planning → fill → validation & repair |
| 🔒 **Closed-World Guarantee** | Every node is a registered component or an explicit fallback — no invented component types |
| 🎨 **Ontology-Based Design System** | Atomic Design (Atom / Molecule / Organism / Template) encoded as an RDF/TTL ontology |
| 💬 **Streaming Chat Interface** | SSE-based real-time UI generation inside the conversational flow |
| 🔧 **OGen Studio** | Visually author the ontology: scan components → edit metadata → generate TTL → sync to backend |

---

## Repository Structure

```
Ogen/
├── apps/
│   ├── front/                    # SvelteKit frontend demo (port 5173)
│   │   └── src/routes/           # / (chat), /design-studio, /assistant, /arena, /render
│   └── server/                   # FastAPI backend (port 8011)
│       └── main.py               # API endpoints + LangGraph agent
│
├── packages/
│   ├── ogen_stream/              # Core Python library
│   │   └── src/ogen_stream/
│   │       ├── engine.py         # OgenEngine — KG reasoning engine
│   │       ├── ui_generator.py   # UIGenerationPipeline
│   │       ├── tools.py          # LangChain tool wrapper
│   │       ├── stream.py         # SSE event types
│   │       └── ogen-core.ttl     # Core ontology (Atomic Design vocabulary)
│   ├── svelte/                   # @ogen/svelte — frontend runtime (OgenRuntime, OgentRuntime, UIRenderer)
│   └── design-studio/            # @ogen/design-studio — ontology authoring UI
│
├── start.sh                      # Development server launcher
├── pyproject.toml                # Python workspace (uv)
└── pnpm-workspace.yaml           # Node.js workspace (pnpm)
```

---

## Getting Started

### Prerequisites

| Tool | Version | Purpose |
|------|---------|---------|
| **Python** | ≥ 3.11 | Backend engine |
| **Node.js** | ≥ 18 | Frontend |
| **pnpm** | latest | Node.js package manager |
| **uv** | latest | Python package manager |

An **OpenAI API key** (or any OpenAI-compatible endpoint — a local model server, Azure, a proxy/gateway) is required for the LLM calls.

### Installation

```bash
# 1. Clone
git clone https://github.com/SSU-NLP/OGen.git
cd OGen

# 2. Python dependencies (uv workspace: apps/server + packages/ogen_stream)
uv sync

# 3. Node dependencies (pnpm workspace: apps/* + packages/*)
pnpm install

# 4. Environment
cp .env.example .env
# then edit .env (see Configuration below)
```

### Configuration

Set variables in `.env`:

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `OPENAI_API_KEY` | ✅ | — | API key for the LLM calls |
| `OPENAI_BASE_URL` | — | OpenAI API | Point LLM calls at any OpenAI-compatible endpoint (local server, Azure, gateway). Applies to both `/generate-ui` and `/chat/stream` |
| `OGEN_MODEL` | — | `gpt-5` | Model id used for the pipeline stages. Must be served by the endpoint above |
| `LANGSMITH_TRACING` / `LANGSMITH_API_KEY` / `LANGSMITH_PROJECT` | — | — | Optional LangSmith tracing |

> **Advanced:** constrained decoding (`OGEN_CONSTRAINED_FILL`), sampling (`OGEN_TEMPERATURE`, `OGEN_SEED`), and token-limit knobs are used mainly by the evaluation scripts (see **Evaluation** below) and are optional for normal use. The reasoning + on-device-fill two-model split is described under **On-device serving**.

### Running

```bash
./start.sh
```

This builds the workspace libraries, then launches both servers:

- **Frontend** → http://localhost:5173 (SvelteKit + Vite)
- **Backend** → http://localhost:8011 (FastAPI + Uvicorn)

> The frontend is wired to the backend at `http://localhost:8011`. If you change the backend port, update the URLs in `apps/front/src/routes/`.

Or start each individually:

```bash
# Backend
cd apps/server && uv run uvicorn main:app --reload --host 0.0.0.0 --port 8011

# Frontend
cd apps/front && pnpm dev
```

---

## Usage

### 1. Author a design system (OGen Studio)

Open **http://localhost:5173/design-studio**. Register your components, edit their metadata, property schemas, and composition relations (`hasPart`), preview the rendering, then generate the TTL and sync it to the backend. The synced ontology is immediately used for generation.

### 2. Generate UIs from chat

Open **http://localhost:5173**. Connect a design-system ontology, then type a request (e.g. *"Build a shopping cart checkout"*). OGen analyzes the request, plans the structure from the ontology, fills content with the model, validates it, and renders the resulting UI inline with the text answer.

### 3. Pairwise study (optional)

**http://localhost:5173/arena** hosts the blinded pairwise A/B interface (OGen vs. baseline) used for the user study, with results under `/arena/results`.

### API

The backend exposes:

| Method | Endpoint | Purpose |
|--------|----------|---------|
| `POST` | `/generate-ui` | Synchronous one-shot generation. Body: `{ "query": "...", "context": "default" }` |
| `GET` / `POST` | `/chat/stream` | Agentic streaming generation over SSE (EventSource requires `GET`) |
| `POST` | `/api/connect` | Load a design-system ontology. Body: `{ "ttl_content": "...", "base_iri": "...", "force": false }` |
| `GET` | `/api/connect/status` | Current connection status |
| `POST` | `/arena/*`, `/survey/*` | Pairwise-study and survey endpoints |

CORS is wide-open (`allow_origins=["*"]`) for development.

### Using OGen as a library

The engine is framework-agnostic and can be embedded in any Python stack (e.g. as an agent tool):

```python
from ogen_stream import OgenEngine

engine = OgenEngine(
    openai_api_key="sk-...",            # any OpenAI-compatible key
    openai_base_url=None,               # e.g. "http://localhost:1235/v1" for a local server
    persistence_dir="./ogen_data",      # where the connected design-system TTL is stored
)

# The core Atomic-Design ontology loads automatically; add your own design system
# via the server's POST /api/connect endpoint (persisted under persistence_dir).

result = engine.reason("Build a shopping cart checkout", context_mode="default")
# -> a UI spec (dict) on success, or {"error": ...} when the request cannot be grounded
#    in the connected design system (closed-world: no hallucinated components).
```

Design-system TTL conventions: nodes need `rdfs:label` to be indexed, parent→child links use `ex:hasPart`, and each generated component `id` is the URI fragment after `#` (or the last `/`) — this id must match the key in the frontend component registry.

### On-device / OpenAI-compatible serving

Set `OPENAI_BASE_URL` to a local model server and `OGEN_MODEL` to a small model to run fully on-device. Because the ontology handles structure deterministically, only content filling is delegated to the model, so a small model is sufficient. For a stronger request-understanding stage while keeping a small on-device fill model, configure a separate reasoning model via `OGEN_REASONING_MODEL` (and `OGEN_REASONING_BASE_URL`).

---

## Citation

```bibtex
@misc{cho2026ogen,
  title  = {OGen: Ontology-Grounded Generative UI in Enterprise Design Systems via Knowledge Graphs},
  author = {Cho, Seonghyeon and Park, Chanjun},
  year   = {2026},
  url    = {https://github.com/SSU-NLP/OGen}
}
```

## Acknowledgments

This work was supported by the Korea Internet & Security Agency (KISA) grant funded by the Korea government (PIPC) (No. RS-2026-25526342, Development of Technologies for Preventing Sensitive Information Inference and Risk Assessment in Foundation Model Operations). This work was also supported by the National Research Foundation of Korea (NRF) grant funded by the Korea government (MSIT) (RS-2026-25483747). This research was supported by the Culture, Sports and Tourism R&D Program through the Korea Creative Content Agency grant funded by the Ministry of Culture, Sports and Tourism in 2026 (Project Name: Develop AI agent technology to connect knowledge through public cultural facility-based discussion and communication, Project Number: RS-2026-25520645). This work was supported by the Institute of Information & Communications Technology Planning & Evaluation(IITP)-Innovative Human Resource Development for Local Intellectualization program grant funded by the Korea government(MSIT) (IITP-2026-RS-2022-00156360).

Lastly, we gratefully acknowledge VESSL for providing GPU resources.

<p align="center">
  <img src="assets/vessl_logo.svg" alt="VESSL AI" width="200" />
</p>

## License

Released under the [Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International License](https://creativecommons.org/licenses/by-nc-sa/4.0/) (CC BY-NC-SA 4.0). See [LICENSE](LICENSE) for the full text.

Anyone may use, share, and adapt this work for research and other non-commercial purposes, with attribution and under the same license. Commercial use is not permitted.
