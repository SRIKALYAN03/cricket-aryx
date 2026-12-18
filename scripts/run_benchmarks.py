#!/usr/bin/env python3
"""Run zero-cost Cricket-on-Aryx benchmarks:
  1) Aryx Accuracy Lab (/lab/ab): Ontology ON vs. Ontology OFF using free local Ollama
  2) Multi-Hop Cricket Agent over Aryx Graph API + free local Ollama
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
from cricket_agent import AryxCricketGraph, synthesize_with_ollama  # noqa: E402

QUESTIONS = [
    "How has Virat Kohli performed against spin bowlers at M. A. Chidambaram Stadium, and why does the pitch favor those bowlers?",
    "Compare Jasprit Bumrah's matchup against Virat Kohli and MS Dhoni, including their franchise and auction value.",
    "Which players in our dataset are best suited for Middle Overs at M. A. Chidambaram Stadium (Chepauk) based on both pitch reports and bowling style?",
]


def post_json(url: str, body: dict) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=300) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark Aryx Accuracy Lab + Multi-Hop Cricket Agent")
    parser.add_argument("--api-url", default="http://localhost:8088")
    parser.add_argument("--workspace-id", type=int, default=None)
    parser.add_argument("--model", default="qwen2.5:3b")
    parser.add_argument("--ollama-url", default="http://localhost:11434")
    args = parser.parse_args()

    ws_id = args.workspace_id
    if ws_id is None:
        ws_id = json.loads((ROOT / ".workspace_state.json").read_text(encoding="utf-8"))["workspace_id"]

    graph = AryxCricketGraph(args.api_url, ws_id)
    out = {"workspace_id": ws_id, "model": args.model, "benchmarks": []}

    for idx, q in enumerate(QUESTIONS, 1):
        print(f"\n==================== Q{idx} ====================", flush=True)
        print(f"Question: {q}", flush=True)

        # 1. Multi-Hop Aryx Cricket Agent (free Ollama + 2-hop verified subgraph)
        dossier = graph.build_multihop_dossier(q)
        agent_answer = synthesize_with_ollama(dossier, args.ollama_url, args.model)
        print(f"\n[Multi-Hop Aryx Agent ({args.model}, {len(dossier['citations'])} citations)]:", flush=True)
        print(agent_answer, flush=True)

        # 2. Aryx Accuracy Lab A/B (Ontology ON vs Ontology OFF)
        lab = post_json(f"{args.api_url.rstrip('/')}/lab/ab", {"question": q, "workspace_id": ws_id})
        print(f"\n[Aryx Accuracy Lab A/B Scorecard]: {json.dumps(lab.get('scorecard'))}", flush=True)
        print(f"  ON : {(lab.get('on', {}).get('answer') or '')[:260]}", flush=True)
        print(f"  OFF: {(lab.get('off', {}).get('answer') or '')[:260]}", flush=True)

        out["benchmarks"].append({
            "question": q,
            "multihop_agent": {
                "answer": agent_answer,
                "citations_count": len(dossier["citations"]),
                "aggregate_matchup_totals": dossier["aggregate_matchup_totals"],
                "citations": dossier["citations"],
            },
            "aryx_accuracy_lab": lab,
        })

    out_path = ROOT / "benchmarks" / "latest_results.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\nSaved full benchmark results to {out_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
