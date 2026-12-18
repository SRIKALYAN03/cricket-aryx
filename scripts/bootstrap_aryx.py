#!/usr/bin/env python3
"""Bootstrap the Cricket Analytics knowledge graph inside a self-hosted Aryx Lite instance.

Zero paid API keys required — configures local Ollama (default: qwen2.5:3b),
ingests the cricket datasets, resolves abbreviated player names via Aryx's
HITL Corrections API, adjudicates false-positive matchup pairs, exports the
resolved ontology as RDF/OWL Turtle, and issues a local MCP bearer token.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def api(base: str, method: str, path: str, body: dict | None = None) -> Any:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw.strip() else {}


def _name_tokens(name: str) -> list[str]:
    return [t for t in re.split(r"[\s.]+", name.strip().lower()) if t]


def _is_cricket_alias(alias: str, canonical: str) -> bool:
    """Match cricket name abbreviations like 'V. Kohli' -> 'Virat Kohli' or 'M. S. Dhoni' -> 'MS Dhoni'."""
    a_toks = _name_tokens(alias)
    c_toks = _name_tokens(canonical)
    if not a_toks or not c_toks:
        return False
    if a_toks == c_toks:
        return True
    # Must share surname
    if a_toks[-1] != c_toks[-1]:
        return False
    a_given = "".join(a_toks[:-1])
    c_given = "".join(c_toks[:-1])
    if not a_given or not c_given:
        return False
    # Exact initials match ("ms" == "ms" for "M. S. Dhoni" vs "MS Dhoni")
    if a_given == c_given:
        return True
    # Single-initial prefix match ("v" matches "virat", "j" matches "jasprit", "r" matches "ravindra")
    if len(a_given) == 1 and c_given.startswith(a_given):
        return True
    # Multi-initial match ("ms" matches initials of ["mahendra", "singh"])
    c_initials = "".join(t[0] for t in c_toks[:-1])
    if a_given == c_initials:
        return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap Cricket Analytics in Aryx Lite")
    parser.add_argument("--api-url", default="http://localhost:8088", help="Aryx API base URL")
    parser.add_argument("--workspace", default="Cricket Analytics", help="Workspace name")
    parser.add_argument("--model", default="qwen2.5:3b", help="Local Ollama model name")
    parser.add_argument("--recreate", action="store_true", help="Delete existing workspace with the same name first")
    parser.add_argument("--data-dir", default=str(ROOT / "data"), help="Directory containing cricket data files")
    parser.add_argument("--skip-mcp-token", action="store_true", help="Skip issuing a new MCP bearer token")
    args = parser.parse_args()

    base = args.api_url.rstrip("/")
    data_dir = Path(args.data_dir)

    # 1. Verify Aryx API health
    health = api(base, "GET", "/health")
    if health.get("status") != "ok":
        print(f"ERROR: Aryx API unhealthy: {health}", file=sys.stderr)
        return 1
    print(f"[1/7] Aryx API healthy at {base}")

    # 2. Configure free local Ollama model in Aryx live Settings
    llm_cfg = api(base, "POST", "/admin/llm/config", {
        "provider": "ollama",
        "menial_model": args.model,
        "answer_model": args.model,
        "endpoint": "http://ollama:11434",
        "api_key": "",
    })
    print(f"[2/7] Configured local Ollama model: {llm_cfg.get('answer_model')}")

    # 3. Create (or recreate) workspace
    workspaces = api(base, "GET", "/admin/workspaces")
    existing = next((w for w in workspaces if w.get("name") == args.workspace), None)
    if existing:
        if args.recreate:
            api(base, "DELETE", f"/admin/workspaces/{existing['id']}")
            print(f"      Deleted existing workspace id={existing['id']} ({args.workspace})")
        else:
            print(f"ERROR: Workspace '{args.workspace}' already exists (id={existing['id']}). Re-run with --recreate.", file=sys.stderr)
            return 1

    ws = api(base, "POST", "/admin/workspaces", {
        "name": args.workspace,
        "description": "Free open-source IPL cricket scouting, matchup, and venue pitch knowledge graph",
        "context": "Cricket analytics knowledge graph linking canonical Players, Franchises, Matches, MatchDeliveries, Venues, and PitchReports.",
    })
    ws_id = ws["id"]
    print(f"[3/7] Created workspace '{args.workspace}' (id={ws_id})")

    # 4. Apply Brief + Graph Plan and ingest all three cricket files
    brief = json.loads((ROOT / "ontology" / "cricket_brief.json").read_text(encoding="utf-8"))
    graph_plan = json.loads((ROOT / "ontology" / "cricket_graph_plan.json").read_text(encoding="utf-8"))
    api(base, "POST", "/admin/smart/apply", {
        "workspace_id": ws_id,
        "brief": brief,
        "graph_plan": graph_plan,
    })

    files = [
        data_dir / "players_auction.csv",
        data_dir / "match_deliveries.csv",
        data_dir / "venue_pitch_reports.json",
    ]
    for fp in files:
        if not fp.exists():
            print(f"ERROR: Missing data file: {fp}", file=sys.stderr)
            return 1

    cmd = [
        "curl", "-sS", "-X", "POST", f"{base}/admin/ingest/file",
        "-F", f"workspace_id={ws_id}",
        "-F", f"graph_plan={json.dumps(graph_plan)}",
    ]
    for fp in files:
        cmd += ["-F", f"files=@{fp}"]
    job = json.loads(subprocess.check_output(cmd, text=True))
    job_id = job["job_id"]

    for _ in range(90):
        st = api(base, "GET", f"/admin/jobs/{job_id}")
        if st.get("status") in ("complete", "failed", "cancelled"):
            break
        time.sleep(1.5)
    if st.get("status") != "complete":
        print(f"ERROR: Ingest job failed: {st}", file=sys.stderr)
        return 1
    print(f"[4/7] Ingested {len(files)} files cleanly (job={job_id[:8]}...)")

    # 5. HITL Adjudication + Cricket Alias Resolution + PitchReport Tactical Links
    pending = api(base, "GET", f"/adjudication?workspace_id={ws_id}&status=pending")
    rejected_pairs = 0
    for row in pending:
        prev = api(base, "GET", f"/adjudication/{row['id']}/preview?workspace_id={ws_id}")
        # Distinct MatchDelivery rows (different phase or bowler) should not merge
        if prev.get("left", {}).get("type") == "MatchDelivery":
            api(base, "POST", f"/adjudication/{row['id']}/decide?workspace_id={ws_id}", {
                "approve": False,
                "decided_by": "cricket-bootstrap",
            })
            rejected_pairs += 1

    entities_resp = api(base, "GET", f"/data/entities?workspace_id={ws_id}&limit=500")
    items = entities_resp.get("items", [])

    # Canonical players come from csv.players_auction (carry full_name + auction_price_cr)
    canonical_players = [
        e for e in items
        if e.get("type") == "Player" and any(s.get("dataset") == "players_auction" for s in e.get("sources", []))
    ]
    dim_players = [
        e for e in items
        if e.get("type") == "Player" and not any(s.get("dataset") == "players_auction" for s in e.get("sources", []))
    ]

    merges_done = 0
    for dup in dim_players:
        dup_name = dup.get("attributes", {}).get("name") or dup.get("name", "")
        match = next(
            (c for c in canonical_players if _is_cricket_alias(dup_name, c.get("attributes", {}).get("full_name") or c.get("name", ""))),
            None,
        )
        if match:
            api(base, "POST", f"/admin/workspaces/{ws_id}/corrections", {
                "kind": "merge",
                "entity_id": dup["id"],
                "target_id": match["id"],
            })
            merges_done += 1

    # Link PitchReports to canonical players explicitly named in their tactical notes
    pitch_reports = [e for e in items if e.get("type") == "PitchReport"]
    links_done = 0
    for pr in pitch_reports:
        note = (pr.get("attributes", {}).get("tactical_note") or "").lower()
        for p in canonical_players:
            pname = p.get("attributes", {}).get("full_name") or p.get("name", "")
            if pname and pname.lower() in note:
                rel_name = "FAVORS_BOWLER" if any(k in note for k in ("lower economy", "spinners", "rewards")) else "MENTIONS_PLAYER"
                api(base, "POST", f"/admin/workspaces/{ws_id}/corrections", {
                    "kind": "link",
                    "entity_id": pr["id"],
                    "target_id": p["id"],
                    "name": rel_name,
                })
                links_done += 1

    print(f"[5/7] Resolved entities: {merges_done} player aliases merged, {rejected_pairs} false-positive adjudication(s) rejected, {links_done} pitch-report player links pinned")

    # 6. Export standard RDF/OWL Turtle ontology with provenance
    api(base, "POST", "/ontology/config", {
        "enabled": True,
        "formats": ["turtle", "json-ld"],
        "base_uri": "https://cricket-aryx.open/ontology/",
        "include_provenance": True,
    })
    with urllib.request.urlopen(f"{base}/ontology/export?workspace_id={ws_id}&format=turtle", timeout=30) as r:
        ttl = r.read().decode("utf-8")
    ttl_path = ROOT / "ontology" / "cricket_ontology.ttl"
    ttl_path.write_text(ttl, encoding="utf-8")
    print(f"[6/7] Exported RDF/OWL Turtle ontology ({len(ttl.splitlines())} lines) -> {ttl_path}")

    # 7. Issue local MCP token and save gitignored config
    summary = api(base, "GET", f"/data/summary?workspace_id={ws_id}")
    state = {"workspace_id": ws_id, "workspace_name": args.workspace, "api_url": base, "model": args.model}
    if not args.skip_mcp_token:
        tok = api(base, "POST", "/admin/mcp/tokens", {"label": f"cricket-aryx-ws{ws_id}"})
        raw_token = tok.get("token", "")
        mcp_cfg = {
            "mcpServers": {
                "aryx-cricket": {
                    "url": "http://localhost:8765/sse",
                    "headers": {"Authorization": f"Bearer {raw_token}"},
                }
            }
        }
        (ROOT / ".mcp_config.local.json").write_text(json.dumps(mcp_cfg, indent=2), encoding="utf-8")
        print(f"[7/7] Issued Aryx MCP token (id={tok.get('id')}) -> .mcp_config.local.json (gitignored)")
    else:
        print("[7/7] Skipped MCP token issuance")

    (ROOT / ".workspace_state.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
    print("\nBootstrap complete! Graph summary:")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
