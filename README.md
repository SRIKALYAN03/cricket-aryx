# Cricket-on-Aryx (Free & Open-Source Starter Kit)

An **MIT-licensed, \$0-API-cost** cricket ontology, entity-resolution, and multi-hop AI analytics starter kit powered by **[Aryx Lite](https://github.com/giggsoinc/aryx)** and free local **Ollama** (`qwen2.5:3b`).

Connects disconnected cricket sources—player auction sheets, ball-by-ball matchup logs (with inconsistent player name abbreviations like `V. Kohli` vs `Virat Kohli`, `M. S. Dhoni` vs `MS Dhoni`), and venue pitch scouting reports—into one canonical **Knowledge Graph** with full row-level provenance, RDF/OWL export, MCP agent access, and verifiable Accuracy Lab (Ontology ON vs. OFF) benchmarks.

---

## Architecture

```mermaid
flowchart LR
    A["players_auction.csv"] --> D["Aryx Lite (Postgres + pgvector)"]
    B["match_deliveries.csv<br/>(or Cricsheet.org JSON)"] --> D
    C["venue_pitch_reports.json"] --> D
    D --> E["HITL Entity Resolution<br/>(V. Kohli -> Virat Kohli)"]
    E --> F["Resolved Cricket Graph<br/>24 Entities · 39 Edges · Provenance"]
    F --> G["Aryx /ask & Accuracy Lab (/lab/ab)"]
    F --> H["Aryx MCP Server (:8765/sse)"]
    F --> I["Multi-Hop Cricket Agent<br/>(2-hop Graph API + Free Ollama qwen2.5:3b)"]
    F --> J["RDF/OWL Turtle Export<br/>(ontology/cricket_ontology.ttl)"]
```

---

## Zero-Cost Requirements
- **Docker + Docker Compose v2** (~8 GB RAM)
- **Python 3.10+** (standard library only — zero `pip install` dependencies required)
- **No paid API keys** — runs 100% locally on open-weight **Ollama** (`qwen2.5:3b`)

---

## Try It Instantly (Zero Docker!)

You don't need Docker or a backend to test the ontology, entity resolution, or multi-hop Q&A:

- **Open [`ui/index.html`](ui/index.html)** directly in any browser (or enable **GitHub Pages** on this repository's `ui/` folder for a free public live demo URL).
- Pre-loaded with the real exported Aryx Lite workspace snapshot (`24` canonical entities, `39` relationships, `10` standing HITL rules, RDF/OWL export, and `qwen2.5:3b` Accuracy Lab benchmarks).
- Supports **in-browser CSV upload** (`players_auction.csv` / `match_deliveries.csv`), live **HITL alias adjudication**, **multi-hop Q&A with clickable provenance**, and an optional **Connect Live Aryx** toggle when you run Aryx Lite locally.

---

## Full Local Stack (Optional — Docker + Free Ollama)

### 1. Start Aryx Lite locally
```bash
git clone https://github.com/giggsoinc/aryx.git
cd aryx
cp .env.example .env
# Build from main source so Postgres-only graph storage matches docker-compose.yml
docker compose up -d --build
# Pull free open-weight qwen2.5:3b into Ollama
docker exec aryx-ollama-1 ollama pull qwen2.5:3b
```

### 2. Bootstrap the Cricket Ontology & Resolve Entities
From this repository (`cricket-aryx/`):
```bash
python3 scripts/bootstrap_aryx.py --recreate --model qwen2.5:3b
```
This single command:
1. Configures Aryx Lite to use free local `qwen2.5:3b` (no API keys).
2. Creates the `Cricket Analytics` workspace and applies [cricket_brief.json](ontology/cricket_brief.json) + [cricket_graph_plan.json](ontology/cricket_graph_plan.json).
3. Ingests [players_auction.csv](data/players_auction.csv), [match_deliveries.csv](data/match_deliveries.csv), and [venue_pitch_reports.json](data/venue_pitch_reports.json).
4. Resolves abbreviated player names (`V. Kohli`, `J. Bumrah`, `M. S. Dhoni`, `R. Jadeja`) into **5 canonical golden `Player` entities** via Aryx's standing HITL Corrections API (`alias` rules) and rejects false-positive `MatchDelivery` merge candidates in `/adjudication`.
5. Exports the full resolved graph + provenance as standard RDF/OWL Turtle to [ontology/cricket_ontology.ttl](ontology/cricket_ontology.ttl).
6. Issues a local Aryx MCP bearer token and writes `.mcp_config.local.json` (gitignored).

### 3. Ask Multi-Hop Cricket Questions (100% Free Local AI)
```bash
# Narrated by free local Ollama qwen2.5:3b strictly from verified multi-hop Aryx facts
python3 agent/cricket_agent.py \
  "Compare Jasprit Bumrah's matchup against Virat Kohli and MS Dhoni, including their franchise and auction value."

# Pure deterministic JSON dossier with zero LLM latency
python3 agent/cricket_agent.py --no-llm \
  "How has Virat Kohli performed against spin bowlers at M. A. Chidambaram Stadium, and why does the pitch favor those bowlers?"
```

### 4. Scale to Real Open Cricket Data (Cricsheet.org)
Download any free T20 / IPL / T20I ball-by-ball JSON archive from [cricsheet.org/downloads](https://cricsheet.org/downloads/) and convert it directly into an Aryx-ready matchup CSV:
```bash
python3 scripts/load_cricsheet.py \
  --input path/to/ipl_json.zip \
  --output data/match_deliveries.csv \
  --limit 50
```

### 5. Run Benchmarks (Aryx Accuracy Lab + Multi-Hop Agent)
```bash
python3 scripts/run_benchmarks.py --model qwen2.5:3b
```

---

## Verified Local Benchmark Results (`qwen2.5:3b`, \$0 API Cost)

| Query | Aryx Accuracy Lab — Ontology ON | Aryx Accuracy Lab — Ontology OFF | Multi-Hop Cricket Agent (`agent/cricket_agent.py`) |
|---|---|---|---|
| **Q1:** Virat Kohli vs. spin at Chepauk + pitch factor | `grounded: true` · 4 citations | `grounded: false` · 0 citations (generic guess) | Exact: **27 runs / 32 balls (SR 84.4, 0 dismissals)** vs. Jadeja (16 off 18) & Rashid (11 off 14) + Chepauk dry red-soil pitch note (18% lower spin economy) |
| **Q2:** Bumrah vs. Kohli & Dhoni (franchise + auction price) | `grounded: true` · 7 citations · 6 source records | `grounded: false` · 0 citations (refused / no data) | Exact: Kohli (RCB, ₹21.0 Cr: 14 off 12, 1 out, SR 116.7 in Powerplay) & Dhoni (CSK, ₹4.0 Cr: 19 off 10, 1 out, SR 190.0 in Death Overs); Bumrah (MI, ₹18.0 Cr) |
| **Q3:** Best Middle-Overs bowlers at Chepauk | `grounded: true` · 4 citations | `grounded: false` · 0 citations (refused) | Exact: **Ravindra Jadeja** (CSK, Slow left-arm orthodox) & **Rashid Khan** (GT, Legbreak googly), linked via `FAVORS_BOWLER` |

---

## Why Structured JSON for Pitch Reports & Multi-Hop Agent?
Two practical Aryx Lite behaviors discovered while building this project:
1. **PII Screening on Unstructured PDFs:** Aryx Lite runs a fail-closed Presidio PII gate on raw PDF/DOCX text chunks, masking public stadium and player names (`M. A. Chidambaram Stadium`, `Ravindra Jadeja`, `Rashid Khan`) to `<PERSON>` / `<LOCATION>`. Storing scouting reports as structured JSON (or ruled tables inside PDF/DOCX with `tables_only=true`) preserves public sports entity names verbatim.
2. **Multi-Hop Traversal for Small Local Models:** Aryx's built-in `/ask` retrieves 1-hop neighbors, which can leave small 1.5B–3B local models missing 2-hop attributes (like `MatchDelivery.runs_scored` or `PitchReport.surface`). `agent/cricket_agent.py` resolves 2–3 hops deterministically via Aryx's `/data/entities` and `/graph` APIs before handing the exact verified subgraph to Ollama.

---

## Licensing, Attribution & Trademarks (Important!)
- **This repository (`SRIKALYAN03/cricket-aryx`)** is an **independent community project** licensed under the **[MIT License](LICENSE)** — free to use, modify, share, and publish. It is **not a fork** of `giggsoinc/aryx` and contains no Giggso source code.
- **Built for & Credited to Aryx Lite by Giggso Inc.:** This project integrates with and showcases **[Aryx Lite](https://github.com/giggsoinc/aryx)** by **Giggso Inc.** as a separate self-hosted backend engine. Aryx Lite is licensed separately by Giggso Inc. under the **Business Source License 1.1 (BSL 1.1)**, converting to **GPL-3.0-or-later on 2029-07-15**. Under BSL 1.1's Additional Use Grant, anyone can self-host Aryx Lite for personal projects, demos, academic research, or internal company use—just do not host Aryx Lite itself as a commercial multi-tenant SaaS before the change date without a commercial license from Giggso.
- **Trademarks & Non-Endorsement:** *"Aryx"* and *"Giggso"* are trademarks of **Giggso Inc.** This project is not officially affiliated with, sponsored by, or endorsed by Giggso Inc.
- **Want to contribute to Aryx itself?** To submit code changes directly to Giggso's core engine, fork **[giggsoinc/aryx](https://github.com/giggsoinc/aryx)** directly (contributions to `giggsoinc/aryx` are covered by their BSL 1.1 `CONTRIBUTING.md`).
