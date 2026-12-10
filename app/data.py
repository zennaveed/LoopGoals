"""Local, precomputed squad data used by the game engine."""
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DATA_FILE = DATA_DIR / "squads.json"
POSITIONS = ("GK", "DEF", "MID", "FWD")


@dataclass(frozen=True)
class Player:
    id: str
    name: str
    pos: str
    rating: int
    rating_source: str = "EA FC 27"
    rating_estimated: bool = False
    origin_team: str | None = None

    @property
    def price(self) -> int:
        """Draft price in game credits (m), based on overall rating."""
        return max(1, round((self.rating - 60) ** 2 / 8)) if self.rating > 60 else 1


@dataclass(frozen=True)
class Squad:
    team_id: str
    team: str
    season: str
    players: tuple[Player, ...]
    squad_rating: float = 0.0
    starting_xi_rating: float = 0.0
    power_index: float = 0.0
    squad_rank: int = 0
    estimated_players: int = 0


def read_snapshot(path: Path = DATA_FILE) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(
            f"No local squad data found at {path}. Run 'python run.py' to bootstrap it automatically."
        )
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw.get("squads"), list) or not raw["squads"]:
        raise ValueError(f"Dataset is empty or invalid: {path}")
    return raw


def load_squads(path: Path = DATA_FILE, min_squads: int = 8) -> list[Squad]:
    raw = read_snapshot(path)
    squads: list[Squad] = []
    for s in raw["squads"]:
        players = tuple(
            Player(
                str(p.get("id") or f'{s["team_id"]}-{s["season"]}-{i}'),
                p["name"],
                p["pos"],
                int(p["rating"]),
                str(p.get("rating_source", "EA FC 27")),
                bool(p.get("rating_estimated", False)),
                p.get("origin_team"),
            )
            for i, p in enumerate(s["players"])
            if p.get("pos") in POSITIONS
        )
        if players:
            squads.append(Squad(
                team_id=str(s["team_id"]),
                team=s["team"],
                season=s.get("season", raw.get("season", "Unknown")),
                players=players,
                squad_rating=float(s.get("squad_rating", 0)),
                starting_xi_rating=float(s.get("starting_xi_rating", 0)),
                power_index=float(s.get("power_index", 0)),
                squad_rank=int(s.get("squad_rank", 0)),
                estimated_players=int(s.get("estimated_players", 0)),
            ))
    if len(squads) < min_squads:
        raise ValueError(f"Dataset contains only {len(squads)} usable squads; at least {min_squads} are required.")
    return squads


def load_metadata(path: Path = DATA_FILE) -> dict[str, Any]:
    raw = read_snapshot(path)
    return {
        "season": raw.get("season", "Unknown"),
        "updated_at": raw.get("updated_at"),
        "squad_source": raw.get("squad_source"),
        "ratings_source": raw.get("ratings_source"),
        "ratings_edition": raw.get("ratings_edition"),
        "rating_note": raw.get("rating_note"),
        "team_rank_method": raw.get("team_rank_method"),
        "players": int(raw.get("players", sum(len(s.get("players", [])) for s in raw["squads"]))),
        "estimated_players": int(raw.get("estimated_players", 0)),
    }


def snapshot_is_stale(path: Path = DATA_FILE, max_age_hours: int = 24) -> bool:
    if not path.exists():
        return True
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        updated = datetime.fromisoformat(raw["updated_at"].replace("Z", "+00:00"))
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        age = datetime.now(timezone.utc) - updated.astimezone(timezone.utc)
        return age.total_seconds() > max_age_hours * 3600
    except (KeyError, ValueError, TypeError, json.JSONDecodeError):
        return True
