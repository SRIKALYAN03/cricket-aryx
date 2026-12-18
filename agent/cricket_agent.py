#!/usr/bin/env python3
"""Free, zero-API-cost Multi-Hop Cricket AI Agent over Aryx Lite + Local Ollama.

Why this exists:
  Aryx Lite's built-in /ask uses 1-hop get_neighbors(), which omits 2-hop
  attributes (e.g. Player -> MatchDelivery.runs_scored -> Venue -> PitchReport.surface)
  when synthesizing answers with small local Ollama models.

  This open-source agent reads the resolved entities, edges, and row-level
  provenance straight from Aryx's HTTP Graph & Data APIs, traverses 2-3 hops
  deterministically (computing exact strike rates, runs, balls, dismissals, and
  venue/pitch matches), and then optionally narrates the verified facts using
  free local Ollama (or outputs pure deterministic grounded summaries with --no-llm).
"""
from __future__ import annotations

import argparse
import json
import re
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def _http_json(url: str, method: str = "GET", body: dict | None = None, timeout: int = 120) -> Any:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class AryxCricketGraph:
    """In-memory multi-hop index loaded live from Aryx Lite's Data & Graph APIs."""

    def __init__(self, api_url: str, workspace_id: int) -> None:
        self.api_url = api_url.rstrip("/")
        self.workspace_id = workspace_id
        self.entities: dict[int, dict[str, Any]] = {}
        self.out_edges: dict[int, list[tuple[str, int]]] = {}
        self.in_edges: dict[int, list[tuple[str, int]]] = {}
        self._load()

    def _load(self) -> None:
        ents = _http_json(f"{self.api_url}/data/entities?workspace_id={self.workspace_id}&limit=500")
        for item in ents.get("items", []):
            self.entities[int(item["id"])] = item
        graph = _http_json(f"{self.api_url}/graph?workspace_id={self.workspace_id}")
        for rel in graph.get("relationships", []):
            s, t, name = int(rel["source"]), int(rel["target"]), str(rel["name"])
            self.out_edges.setdefault(s, []).append((name, t))
            self.in_edges.setdefault(t, []).append((name, s))

    def by_type(self, otype: str) -> list[dict[str, Any]]:
        return [e for e in self.entities.values() if e.get("type") == otype]

    def neighbors(self, eid: int, rel_name: str | None = None, direction: str = "both") -> list[dict[str, Any]]:
        ids: list[int] = []
        if direction in ("out", "both"):
            ids.extend(t for r, t in self.out_edges.get(eid, []) if rel_name is None or r == rel_name)
        if direction in ("in", "both"):
            ids.extend(s for r, s in self.in_edges.get(eid, []) if rel_name is None or r == rel_name)
        seen: set[int] = set()
        out: list[dict[str, Any]] = []
        for nid in ids:
            if nid not in seen and nid in self.entities:
                seen.add(nid)
                out.append(self.entities[nid])
        return out

    def display_name(self, e: dict[str, Any]) -> str:
        attrs = e.get("attributes") or {}
        return str(attrs.get("full_name") or attrs.get("venue_name") or attrs.get("name") or e.get("name") or f"#{e['id']}")

    def find_mentioned(self, question: str) -> dict[str, list[dict[str, Any]]]:
        q = question.lower()
        found: dict[str, list[dict[str, Any]]] = {"players": [], "venues": [], "franchises": [], "phases": []}
        for p in self.by_type("Player"):
            pname = self.display_name(p).lower()
            surname = pname.split()[-1]
            if pname in q or re.search(rf"\b{re.escape(surname)}\b", q):
                found["players"].append(p)
        all_prs = self.by_type("PitchReport")
        for v in self.by_type("Venue"):
            vname = self.display_name(v).lower()
            # Also match linked PitchReport aliases like "Chepauk" or city names
            aliases = [vname]
            prs = self.neighbors(v["id"], "PITCH_REPORT_FOR", "in") + [
                pr for pr in all_prs
                if str((pr.get("attributes") or {}).get("venue_name", "")).strip().lower() == vname
            ]
            for pr in prs:
                attrs = pr.get("attributes") or {}
                for k in ("venue_alias", "city"):
                    val = str(attrs.get(k) or "").lower()
                    aliases.extend(tok.strip() for tok in val.split(",") if tok.strip())
            if any(a and a in q for a in aliases):
                found["venues"].append(v)
        for f in self.by_type("Franchise"):
            fname = self.display_name(f).lower()
            if fname in q:
                found["franchises"].append(f)
        for ph in ("powerplay", "middle overs", "death overs"):
            if ph in q:
                found["phases"].append({"phase": ph.title()})
        return found

    def build_multihop_dossier(self, question: str) -> dict[str, Any]:
        """Traverse 2-3 hops from every mentioned entity and compute exact cricket stats + provenance."""
        mentioned = self.find_mentioned(question)
        q_lower = question.lower()
        citations: dict[tuple[int, str, str], dict[str, Any]] = {}

        def cite(e: dict[str, Any]) -> None:
            for s in e.get("sources", []):
                key = (e["id"], s.get("dataset", ""), s.get("record_id", ""))
                citations[key] = {
                    "entity_id": e["id"],
                    "entity_name": self.display_name(e),
                    "entity_type": e.get("type"),
                    "system": s.get("system"),
                    "dataset": s.get("dataset"),
                    "record_id": s.get("record_id"),
                }

        # Collect relevant players (mentioned + any spin/pace players if asked about venue suitability)
        target_players = list(mentioned["players"])
        if not target_players and mentioned["venues"]:
            target_players = self.by_type("Player")

        player_profiles = []
        for p in target_players:
            cite(p)
            attrs = p.get("attributes") or {}
            franchises = [self.display_name(f) for f in self.neighbors(p["id"], "PLAYED_FOR", "out")]
            favored_at = []
            for pr in self.neighbors(p["id"], "FAVORS_BOWLER", "in"):
                cite(pr)
                favored_at.append((pr.get("attributes") or {}).get("venue_name"))
            player_profiles.append({
                "id": p["id"],
                "name": self.display_name(p),
                "franchise": franchises[0] if franchises else attrs.get("franchise"),
                "role": attrs.get("role"),
                "batting_style": attrs.get("batting_style"),
                "bowling_style": attrs.get("bowling_style"),
                "auction_price_cr": float(attrs.get("auction_price_cr", 0)),
                "favored_by_pitch_reports": [v for v in favored_at if v],
                "merged_sources": len(p.get("sources", [])),
            })

        # Collect relevant venues + their linked PitchReports (2-hop)
        target_venues = list(mentioned["venues"])
        # Also attach venues from matchups involving mentioned players
        venue_ids = {v["id"] for v in target_venues}

        # Traverse MatchDeliveries connected to mentioned players or venues
        delivery_ids: set[int] = set()
        for p in mentioned["players"]:
            for d in self.neighbors(p["id"], "BATTED_BY", "in") + self.neighbors(p["id"], "BOWLED_BY", "in"):
                delivery_ids.add(d["id"])
        for v in mentioned["venues"]:
            for d in self.neighbors(v["id"], "PLAYED_AT", "in"):
                delivery_ids.add(d["id"])
        if not delivery_ids:
            delivery_ids = {d["id"] for d in self.by_type("MatchDelivery")}

        matchups = []
        for did in sorted(delivery_ids):
            d = self.entities[did]
            attrs = d.get("attributes") or {}
            batters = self.neighbors(did, "BATTED_BY", "out")
            bowlers = self.neighbors(did, "BOWLED_BY", "out")
            venues = self.neighbors(did, "PLAYED_AT", "out")
            batter = batters[0] if batters else None
            bowler = bowlers[0] if bowlers else None
            venue = venues[0] if venues else None

            # Filter when specific venue or multiple players are named
            if mentioned["venues"] and venue and venue["id"] not in venue_ids:
                continue
            if len(mentioned["players"]) >= 2:
                m_pids = {p["id"] for p in mentioned["players"]}
                if not (batter and bowler and batter["id"] in m_pids and bowler["id"] in m_pids):
                    continue
            if "spin" in q_lower and bowler:
                bstyle = str((bowler.get("attributes") or {}).get("bowling_style", "")).lower()
                if not any(k in bstyle for k in ("spin", "orthodox", "legbreak", "googly", "offbreak")):
                    continue

            cite(d)
            if batter:
                cite(batter)
            if bowler:
                cite(bowler)
            if venue:
                cite(venue)
                if venue["id"] not in venue_ids:
                    target_venues.append(venue)
                    venue_ids.add(venue["id"])

            balls = int(attrs.get("balls_faced", 0))
            runs = int(attrs.get("runs_scored", 0))
            dism = int(attrs.get("dismissals", 0))
            matchups.append({
                "match_id": attrs.get("match_id"),
                "venue": self.display_name(venue) if venue else attrs.get("venue_name"),
                "phase": attrs.get("phase"),
                "batter": self.display_name(batter) if batter else attrs.get("batter_name"),
                "batter_raw_label": attrs.get("batter_name"),
                "bowler": self.display_name(bowler) if bowler else attrs.get("bowler_name"),
                "bowler_raw_label": attrs.get("bowler_name"),
                "bowler_style": (bowler.get("attributes") or {}).get("bowling_style") if bowler else None,
                "balls_faced": balls,
                "runs_scored": runs,
                "dismissals": dism,
                "strike_rate": round((runs / balls) * 100, 1) if balls else 0.0,
            })

        # Aggregate totals across matched rows
        total_balls = sum(m["balls_faced"] for m in matchups)
        total_runs = sum(m["runs_scored"] for m in matchups)
        total_dismissals = sum(m["dismissals"] for m in matchups)

        pitch_reports = []
        seen_pr_ids: set[int] = set()
        all_prs = self.by_type("PitchReport")
        for v in target_venues:
            cite(v)
            vname_lower = self.display_name(v).lower()
            linked_prs = self.neighbors(v["id"], "PITCH_REPORT_FOR", "in")
            matched_prs = [
                pr for pr in all_prs
                if str((pr.get("attributes") or {}).get("venue_name", "")).strip().lower() == vname_lower
            ]
            for pr in linked_prs + matched_prs:
                if pr["id"] in seen_pr_ids:
                    continue
                seen_pr_ids.add(pr["id"])
                cite(pr)
                pattrs = pr.get("attributes") or {}
                favored = [self.display_name(p) for p in self.neighbors(pr["id"], "FAVORS_BOWLER", "out")]
                mentioned_p = [self.display_name(p) for p in self.neighbors(pr["id"], "MENTIONS_PLAYER", "out")]
                pitch_reports.append({
                    "report_id": pattrs.get("report_id"),
                    "venue": self.display_name(v),
                    "venue_alias": pattrs.get("venue_alias"),
                    "surface": pattrs.get("surface"),
                    "tactical_note": pattrs.get("tactical_note"),
                    "favored_bowlers_in_graph": favored,
                    "mentioned_players_in_graph": mentioned_p,
                })

        return {
            "question": question,
            "workspace_id": self.workspace_id,
            "players": player_profiles,
            "matchups": matchups,
            "aggregate_matchup_totals": {
                "matchup_rows": len(matchups),
                "total_balls": total_balls,
                "total_runs": total_runs,
                "total_dismissals": total_dismissals,
                "overall_strike_rate": round((total_runs / total_balls) * 100, 1) if total_balls else 0.0,
            },
            "pitch_reports": pitch_reports,
            "citations": list(citations.values()),
        }


def synthesize_with_ollama(dossier: dict[str, Any], ollama_url: str, model: str, docker_api_container: str = "aryx-api-1") -> str:
    """Use free local Ollama strictly to narrate the verified multi-hop Aryx subgraph."""
    import subprocess
    import urllib.error

    sys_prompt = (
        "You are a cricket analytics assistant grounded STRICTLY in the verified Aryx knowledge-graph "
        "JSON below. Never invent stats, franchises, bowling styles, or auction prices. "
        "Cite exact numbers (runs, balls, strike rate, dismissals, ₹ Cr auction value) and exact pitch report notes. "
        "Be concise and structured with bullet points."
    )
    user_prompt = (
        f"VERIFIED ARYX MULTI-HOP SUBGRAPH:\n{json.dumps(dossier, indent=2)}\n\n"
        f"QUESTION: {dossier['question']}\n\n"
        "Answer accurately using ONLY the facts above:"
    )
    payload = {
        "model": model,
        "stream": False,
        "options": {"temperature": 0.0, "num_predict": 450},
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    try:
        resp = _http_json(f"{ollama_url.rstrip('/')}/api/chat", method="POST", body=payload, timeout=240)
    except (urllib.error.URLError, ConnectionError, OSError):
        # Default Aryx docker-compose keeps Ollama on the internal bridge network (http://ollama:11434)
        py_bridge = (
            "import sys, urllib.request; "
            "req = urllib.request.Request('http://ollama:11434/api/chat', "
            "data=sys.stdin.buffer.read(), headers={'Content-Type': 'application/json'}, method='POST'); "
            "sys.stdout.buffer.write(urllib.request.urlopen(req, timeout=240).read())"
        )
        raw = subprocess.check_output(
            ["docker", "exec", "-i", docker_api_container, "python", "-c", py_bridge],
            input=json.dumps(payload).encode("utf-8"),
            timeout=250,
        )
        resp = json.loads(raw.decode("utf-8"))
    return (resp.get("message") or {}).get("content", "").strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="Free Multi-Hop Cricket AI Agent over Aryx Lite + Ollama")
    parser.add_argument("question", help="Natural-language cricket analytics question")
    parser.add_argument("--api-url", default="http://localhost:8088", help="Aryx API base URL")
    parser.add_argument("--workspace-id", type=int, default=None, help="Aryx workspace ID (reads .workspace_state.json if omitted)")
    parser.add_argument("--ollama-url", default="http://localhost:11434", help="Local Ollama URL (or use docker exec when Ollama port isn't exposed)")
    parser.add_argument("--model", default="qwen2.5:3b", help="Free local Ollama model")
    parser.add_argument("--no-llm", action="store_true", help="Output only the deterministic verified multi-hop JSON dossier (zero LLM calls)")
    args = parser.parse_args()

    ws_id = args.workspace_id
    if ws_id is None:
        state_path = ROOT / ".workspace_state.json"
        ws_id = json.loads(state_path.read_text(encoding="utf-8"))["workspace_id"] if state_path.exists() else 1

    graph = AryxCricketGraph(args.api_url, ws_id)
    dossier = graph.build_multihop_dossier(args.question)

    if args.no_llm:
        print(json.dumps(dossier, indent=2))
        return 0

    answer = synthesize_with_ollama(dossier, args.ollama_url, args.model)
    print(answer)
    print(f"\n--- Provenance ({len(dossier['citations'])} cited source records from Aryx workspace {ws_id}) ---")
    for idx, c in enumerate(dossier["citations"], 1):
        print(f"  [{idx}] {c['entity_type']} '{c['entity_name']}' (#{c['entity_id']}) ← {c['system']}.{c['dataset']} ({c['record_id']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
