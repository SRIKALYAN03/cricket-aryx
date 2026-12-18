#!/usr/bin/env python3
"""Convert free Cricsheet.org ball-by-ball JSON matches into Aryx-ready matchup CSVs.

Download open T20/IPL/ODI JSON zips from https://cricsheet.org/downloads/ and run:
    python3 scripts/load_cricsheet.py --input path/to/ipl_json.zip --output data/cricsheet_deliveries.csv --limit 50

Aggregates ball-by-ball deliveries by (match_id, venue_name, phase, batter_name, bowler_name)
so Aryx can link them cleanly to canonical Players, Venues, Matches, and PitchReports.
"""
from __future__ import annotations

import argparse
import csv
import json
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Iterator

BOWLER_DISMISSAL_KINDS = {
    "bowled",
    "caught",
    "caught and bowled",
    "lbw",
    "stumped",
    "hit wicket",
}


def t20_phase(over_num: int) -> str:
    """0-indexed Cricsheet over number -> T20 phase label."""
    if over_num < 6:
        return "Powerplay"
    if over_num < 15:
        return "Middle Overs"
    return "Death Overs"


def iter_match_jsons(input_path: Path, limit: int | None = None) -> Iterator[tuple[str, dict]]:
    count = 0
    if input_path.is_file() and input_path.suffix.lower() == ".zip":
        with zipfile.ZipFile(input_path) as zf:
            for name in sorted(zf.namelist()):
                if not name.endswith(".json"):
                    continue
                with zf.open(name) as f:
                    yield Path(name).stem, json.load(f)
                count += 1
                if limit and count >= limit:
                    break
    elif input_path.is_dir():
        for fp in sorted(input_path.glob("*.json")):
            yield fp.stem, json.loads(fp.read_text(encoding="utf-8"))
            count += 1
            if limit and count >= limit:
                break
    elif input_path.is_file() and input_path.suffix.lower() == ".json":
        yield input_path.stem, json.loads(input_path.read_text(encoding="utf-8"))
    else:
        raise ValueError(f"Unsupported input path: {input_path} (expected .json, directory of .json, or .zip)")


def aggregate_matches(input_path: Path, output_csv: Path, limit: int | None = None) -> int:
    stats: dict[tuple[str, str, str, str, str], list[int]] = defaultdict(lambda: [0, 0, 0])
    matches_read = 0

    for match_id, data in iter_match_jsons(input_path, limit=limit):
        info = data.get("info", {})
        venue = (info.get("venue") or "Unknown Venue").strip()
        matches_read += 1

        for inning in data.get("innings", []):
            for over_obj in inning.get("overs", []):
                phase = t20_phase(int(over_obj.get("over", 0)))
                for delivery in over_obj.get("deliveries", []):
                    batter = (delivery.get("batter") or "").strip()
                    bowler = (delivery.get("bowler") or "").strip()
                    if not batter or not bowler:
                        continue
                    extras = delivery.get("extras") or {}
                    runs_batter = int((delivery.get("runs") or {}).get("batter", 0))
                    is_wide = "wides" in extras
                    key = (match_id, venue, phase, batter, bowler)
                    if not is_wide:
                        stats[key][0] += 1
                    stats[key][1] += runs_batter
                    for w in delivery.get("wickets") or []:
                        if (w.get("kind") or "").lower() in BOWLER_DISMISSAL_KINDS:
                            stats[key][2] += 1

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "match_id", "venue_name", "phase", "batter_name", "bowler_name",
            "balls_faced", "runs_scored", "dismissals",
        ])
        for (mid, venue, phase, batter, bowler), (balls, runs, dism) in sorted(stats.items()):
            writer.writerow([mid, venue, phase, batter, bowler, balls, runs, dism])

    print(f"Converted {matches_read} Cricsheet match(es) -> {len(stats)} matchup rows in {output_csv}")
    return len(stats)


def main() -> int:
    parser = argparse.ArgumentParser(description="Convert Cricsheet.org JSON files to Aryx match_deliveries.csv")
    parser.add_argument("--input", required=True, help="Cricsheet .json file, directory of .json files, or .zip archive")
    parser.add_argument("--output", required=True, help="Output CSV path")
    parser.add_argument("--limit", type=int, default=None, help="Optional max matches to convert")
    args = parser.parse_args()
    aggregate_matches(Path(args.input), Path(args.output), limit=args.limit)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
