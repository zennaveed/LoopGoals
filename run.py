"""Recommended launcher: refresh stale local data, validate it, then start FastAPI."""
from __future__ import annotations

import argparse
import sys

import uvicorn

from app.data import DATA_FILE, load_metadata, load_squads, snapshot_is_stale
from scripts.refresh_data import refresh_data


def _validate_cache() -> tuple[int, int]:
    squads = load_squads()
    metadata = load_metadata()
    return len(squads), sum(len(s.players) for s in squads)


def main() -> int:
    parser = argparse.ArgumentParser(description="Launch LoopGoals")
    parser.add_argument("--no-refresh", action="store_true", help="Use the existing local data snapshot")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    has_cache = DATA_FILE.exists()
    needs_refresh = not has_cache or (not args.no_refresh and snapshot_is_stale())

    if args.no_refresh and not has_cache:
        print("No local dataset exists. Run 'python run.py' with internet access first.", file=sys.stderr)
        return 1

    if needs_refresh:
        print("\n[LoopGoals] Checking the current squad and ratings data...")
        try:
            snapshot = refresh_data()
            print(
                f"[LoopGoals] Data ready: {len(snapshot['squads'])} clubs / "
                f"{snapshot['players']} players"
            )
        except Exception as exc:
            if not has_cache:
                print("\nCould not create the first data snapshot.", file=sys.stderr)
                print(f"Reason: {exc}", file=sys.stderr)
                print("Connect to the internet and run 'python run.py' again.", file=sys.stderr)
                return 1
            print(f"[LoopGoals] Refresh failed; checking the last saved snapshot. Reason: {exc}")
    elif args.no_refresh:
        print("[LoopGoals] Using the saved local dataset (refresh skipped).")
    else:
        print("[LoopGoals] Local dataset is fresh; no download needed.")

    try:
        clubs, players = _validate_cache()
    except Exception as exc:
        print(f"[LoopGoals] No valid local dataset is available: {exc}", file=sys.stderr)
        return 1

    print(f"[LoopGoals] Ready: {clubs} clubs and {players} players.")
    print(f"\nGame is starting at http://{args.host}:{args.port}/")
    uvicorn.run("app.main:app", host=args.host, port=args.port, reload=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
