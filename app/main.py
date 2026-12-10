import asyncio
import difflib
import hashlib
import random
from collections import Counter
import re
import time
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .data import load_metadata, load_squads
from .engine import BUILD_UP, DIFFICULTIES, FORMATIONS, MAX_REROLLS, PRESSING, STYLES, simulate_tournament

app = FastAPI(title="LoopGoals", version="1.0.2")

# Player portraits are fetched only when a user opens a player profile. The
# in-memory cache and serialized lookup queue keep the public free endpoint
# from being hammered during draft rolls or match playback.
PHOTO_API = "https://www.thesportsdb.com/api/v1/json/123/searchplayers.php"
PHOTO_CACHE: dict[str, tuple[float, dict]] = {}
PHOTO_CACHE_TTL = 7 * 24 * 60 * 60
PHOTO_NEGATIVE_TTL = 30 * 60
PHOTO_LOCK = asyncio.Lock()
PHOTO_LAST_REQUEST = 0.0


# The recommended launcher (run.py) creates/refreshes the local data snapshot
# before Uvicorn imports this module. Keeping import safe also means /docs and
# the health endpoint remain usable when a first-time refresh has not happened.
try:
    SQUADS = load_squads()
    DATA_META = load_metadata()
    DATA_ERROR = None
except (FileNotFoundError, ValueError, KeyError, TypeError) as exc:
    SQUADS = []
    DATA_META = {}
    DATA_ERROR = str(exc)

GAMES: dict[str, dict] = {}  # in-memory for MVP; replace with Redis/DB for online play


def _seed(mode: str) -> int:
    key = f"daily-{datetime.now(timezone.utc).date().isoformat()}" if mode == "daily" else uuid.uuid4().hex
    return int(hashlib.sha256(key.encode()).hexdigest(), 16) % 2**32


def _game(gid: str) -> dict:
    if gid not in GAMES:
        raise HTTPException(404, "Game not found")
    return GAMES[gid]


def _default_positions(formation: str, slot_defs: list[str]) -> list[dict]:
    """Default coordinates create distinct shapes for the supported formations."""
    def spread(count: int, y: float, span: float | None = None) -> list[tuple[float, float]]:
        if count <= 0:
            return []
        if count == 1:
            return [(50.0, y)]
        width = span if span is not None else min(76.0, 24.0 + (count - 1) * 13.0)
        return [(round(50.0 - width / 2 + i * width / (count - 1), 1), y) for i in range(count)]

    coords: list[tuple[float, float]] = [(50.0, 90.0)]
    def_group = [p for p in slot_defs if p == "DEF"]
    mid_count = slot_defs.count("MID")
    fwd_count = slot_defs.count("FWD")
    coords.extend(spread(len(def_group), 72.0, 72.0 if len(def_group) >= 5 else 64.0))

    if formation == "4-2-3-1":
        mids = spread(2, 59.0, 38.0) + spread(3, 40.0, 65.0)
        forwards = spread(1, 22.0)
    elif formation == "4-1-4-1":
        mids = spread(1, 61.0) + spread(4, 42.0, 70.0)
        forwards = spread(1, 21.0)
    elif formation == "3-6-1":
        mids = spread(3, 60.0, 62.0) + spread(3, 40.0, 70.0)
        forwards = spread(1, 21.0)
    elif formation == "4-3-2-1":
        mids = spread(3, 57.0, 60.0) + spread(2, 38.0, 44.0)
        forwards = spread(1, 20.0)
    elif formation == "3-5-2":
        mids = spread(3, 56.0, 64.0) + spread(2, 39.0, 42.0)
        forwards = spread(2, 21.0, 42.0)
    elif formation == "5-3-2":
        mids = spread(3, 48.0, 62.0)
        forwards = spread(2, 22.0, 43.0)
    elif formation == "5-4-1":
        mids = spread(4, 49.0, 70.0)
        forwards = spread(1, 22.0)
    elif formation == "4-5-1":
        mids = spread(5, 49.0, 76.0)
        forwards = spread(1, 22.0)
    else:
        mids = spread(mid_count, 49.0)
        forwards = spread(fwd_count, 22.0)

    coords.extend(mids)
    coords.extend(forwards)
    return [{"index": index, "x": x, "y": y} for index, (x, y) in enumerate(coords)]


def _chemistry_score(xi: dict) -> int:
    counts = Counter(p.get("origin_team") for p in xi.values() if p.get("origin_team"))
    links = sum(count * (count - 1) // 2 for count in counts.values())
    return min(100, 50 + links * 7)


def _view(g: dict) -> dict:
    # Almanac mode withholds both rating and price from the browser during the draft.
    blind = g["mode"] == "almanac"

    def public_player(player):
        if player is None:
            return None
        item = dict(player)
        if blind:
            for key in ("rating", "price", "rating_source", "rating_estimated"):
                item.pop(key, None)
        return item

    current_roll = None
    if g["roll"] is not None:
        current_roll = dict(g["roll"])
        current_roll["players"] = [public_player(p) for p in g["roll"]["players"]]
        if blind:
            current_roll.pop("squad_rank", None)
            current_roll.pop("power_index", None)
    return {
        "id": g["id"], "team_name": g["team_name"], "formation": g["formation"], "style": g["style"],
        "mode": g["mode"], "difficulty": g["difficulty"], "rating_hidden": blind,
        "slots": [{"index": i, "pos": pos, "player": public_player(g["xi"].get(i)),
                   "x": g["positions"][i]["x"], "y": g["positions"][i]["y"]} for i, pos in enumerate(g["slots"])],
        "positions": g["positions"],
        "tactics": {"style": g["style"], "pressing": g["pressing"], "build_up": g["build_up"]},
        "chemistry": _chemistry_score(g["xi"]),
        "budget": None if blind else g["budget"],
        "budget_left": None if blind or g["budget"] is None else g["budget"] - sum(p["price"] for p in g["xi"].values()),
        "rerolls_left": g["rerolls"], "current_roll": current_roll, "done": len(g["xi"]) == 11,
    }


class NewGame(BaseModel):
    team_name: str = Field(default="LoopGoals", min_length=1, max_length=24)
    formation: str = "4-3-3"
    style: str = "balanced"
    pressing: str = "balanced"
    build_up: str = "balanced"
    mode: str = "free"  # free | daily | almanac
    difficulty: str = "standard"  # casual | standard | elite | legendary
    budget: int | None = Field(default=700, ge=0)  # millions; None = unlimited


class SlotPosition(BaseModel):
    index: int = Field(ge=0, le=10)
    x: float = Field(ge=5, le=95)
    y: float = Field(ge=7, le=93)


class PositionUpdate(BaseModel):
    positions: list[SlotPosition] = Field(min_length=11, max_length=11)


class Pick(BaseModel):
    player_id: str
    slot: int = Field(ge=0, le=10)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "data_ready": bool(SQUADS),
        "season": DATA_META.get("season"),
        "squads": len(SQUADS),
        "data_error": DATA_ERROR,
    }


@app.get("/meta")
def meta():
    return {
        "formations": list(FORMATIONS),
        "styles": list(STYLES),
        "pressing": sorted(PRESSING),
        "build_up": sorted(BUILD_UP),
        "modes": ["free", "daily", "almanac"],
        "difficulties": list(DIFFICULTIES),
        "data_ready": len(SQUADS) >= 8,
        "data_error": DATA_ERROR,
        "squads": len(SQUADS),
        "players": sum(len(s.players) for s in SQUADS),
        "season": DATA_META.get("season", "Not loaded"),
        "updated_at": DATA_META.get("updated_at"),
        "ratings_edition": DATA_META.get("ratings_edition"),
        "rating_note": DATA_META.get("rating_note"),
        "estimated_players": DATA_META.get("estimated_players", sum(s.estimated_players for s in SQUADS)),
        "team_rank_method": DATA_META.get("team_rank_method"),
        "squad_source": DATA_META.get("squad_source"),
        "ratings_source": DATA_META.get("ratings_source"),
        "expected_clubs": DATA_META.get("expected_clubs", 36),
    }


@app.get("/rankings")
def rankings():
    """Squad-strength index calculated from the current cached player ratings."""
    ordered = sorted(SQUADS, key=lambda s: (s.squad_rank or 10_000, -s.power_index, s.team.casefold()))
    return {
        "season": DATA_META.get("season", "Not loaded"),
        "updated_at": DATA_META.get("updated_at"),
        "method": DATA_META.get("team_rank_method", "Not available"),
        "items": [
            {
                "rank": s.squad_rank or index,
                "team": s.team,
                "squad_rating": s.squad_rating,
                "starting_xi_rating": s.starting_xi_rating,
                "power_index": s.power_index,
                "players": len(s.players),
                "estimated_players": s.estimated_players,
            }
            for index, s in enumerate(ordered, start=1)
        ],
    }


def _normalise_person_name(value: str) -> str:
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


async def lookup_player_photo(name: str, team: str | None = None) -> dict:
    """Look up a confidently matched real portrait; never substitute generated artwork."""
    global PHOTO_LAST_REQUEST
    key = f"{_normalise_person_name(name)}|{_normalise_person_name(team or '')}"
    now = time.monotonic()
    cached = PHOTO_CACHE.get(key)
    if cached and cached[0] > now:
        return cached[1]

    async with PHOTO_LOCK:
        now = time.monotonic()
        cached = PHOTO_CACHE.get(key)
        if cached and cached[0] > now:
            return cached[1]
        # The documented free tier allows 30 requests/minute. Keep a safety
        # margin and only pay this delay on an explicit profile-photo request.
        wait = max(0.0, 2.1 - (now - PHOTO_LAST_REQUEST))
        if wait:
            await asyncio.sleep(wait)
        PHOTO_LAST_REQUEST = time.monotonic()
        result = {"photo_url": None, "source": None}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(7.0, connect=4.0), follow_redirects=True) as client:
                response = await client.get(
                    PHOTO_API, params={"p": name},
                    headers={"User-Agent": "CleanSheetXI/0.9 (on-demand real player portrait lookup)"},
                )
                response.raise_for_status()
                payload = response.json()
            players = payload.get("player") or []
            target = _normalise_person_name(name)
            matched = None
            best = 0.0
            target_team = _normalise_person_name(team or "")
            for player in players:
                variants = [player.get("strPlayer") or "", player.get("strPlayerAlternate") or ""]
                name_score = max((difflib.SequenceMatcher(None, target, _normalise_person_name(v)).ratio() for v in variants if v), default=0.0)
                if name_score < 0.96:
                    continue
                candidate_team = _normalise_person_name(player.get("strTeam") or "")
                team_score = difflib.SequenceMatcher(None, target_team, candidate_team).ratio() if target_team and candidate_team else 1.0
                # If the provider supplies a team, require it to be a credible match too.
                if target_team and candidate_team and team_score < 0.68:
                    continue
                score = name_score + (0.03 * team_score)
                if score > best:
                    matched, best = player, score
            if matched:
                for field in ("strCutout", "strThumb", "strRender"):
                    candidate = matched.get(field)
                    if candidate and candidate.startswith("https://") and "thesportsdb.com" in candidate.split("/", 3)[2]:
                        result = {"photo_url": candidate, "source": "TheSportsDB"}
                        break
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            # Portraits are optional: an unavailable lookup leaves the profile blank.
            pass
        ttl = PHOTO_CACHE_TTL if result["photo_url"] else PHOTO_NEGATIVE_TTL
        PHOTO_CACHE[key] = (time.monotonic() + ttl, result)
        return result


@app.get("/api/player-photo")
async def player_photo(name: str = Query(min_length=2, max_length=80), team: str | None = Query(default=None, max_length=80)):
    result = await lookup_player_photo(name, team) if team else await lookup_player_photo(name)
    return {"name": name, **result}


@app.post("/games")
def new_game(body: NewGame):
    team_name = re.sub(r"[\x00-\x1f\x7f]", "", body.team_name).strip()
    if not team_name or len(team_name) > 24:
        raise HTTPException(422, "Team name must contain 1–24 visible characters")
    if body.formation not in FORMATIONS or body.style not in STYLES or body.mode not in ("free", "daily", "almanac"):
        raise HTTPException(422, "Invalid formation, style or mode")
    if body.pressing not in PRESSING or body.build_up not in BUILD_UP:
        raise HTTPException(422, "Invalid pressing or build-up tactic")
    if body.difficulty not in DIFFICULTIES:
        raise HTTPException(422, "Invalid difficulty")
    if len(SQUADS) < 8:
        raise HTTPException(503, "Squad data is not ready. Launch with 'python run.py' while connected to the internet to download the current dataset.")
    # Daily Challenge has the same fixed conditions and seeded club deck for everyone (UTC day).
    formation, style, budget, difficulty = body.formation, body.style, body.budget, body.difficulty
    pressing, build_up = body.pressing, body.build_up
    if body.mode == "daily":
        formation, style, budget, difficulty, pressing, build_up = "4-3-3", "balanced", 600, "standard", "balanced", "balanced"
    seed = _seed(body.mode)
    slots = FORMATIONS[formation]
    g = {
        "id": uuid.uuid4().hex[:10], "team_name": team_name, "formation": formation, "style": style,
        "pressing": pressing, "build_up": build_up,
        "mode": body.mode, "difficulty": difficulty, "budget": budget, "slots": slots, "xi": {},
        "positions": _default_positions(formation, slots),
        "rerolls": MAX_REROLLS, "roll": None, "rng": random.Random(seed), "seed": seed,
        "used_squads": set(),
    }
    GAMES[g["id"]] = g
    return _view(g)


def _roll(g: dict):
    options = [s for s in SQUADS if (s.team_id, s.season) not in g["used_squads"]]
    if not options:
        raise HTTPException(409, "No unused squads remain for this draft")
    squad = g["rng"].choice(options)
    g["used_squads"].add((squad.team_id, squad.season))
    g["roll"] = {
        "team": squad.team,
        "season": squad.season,
        "squad_rank": squad.squad_rank,
        "power_index": squad.power_index,
        "players": [
            {
                "id": p.id, "name": p.name, "pos": p.pos, "rating": p.rating,
                "price": p.price, "rating_estimated": p.rating_estimated,
                "rating_source": p.rating_source,
                "origin_team": squad.team,
            }
            for p in squad.players
        ],
    }


@app.post("/games/{gid}/roll")
def roll(gid: str):
    g = _game(gid)
    if len(g["xi"]) == 11:
        raise HTTPException(409, "XI already complete")
    if g["roll"] is not None:
        if g["rerolls"] <= 0:
            raise HTTPException(409, "No rerolls left; pick a player from the current roll")
        g["rerolls"] -= 1
    _roll(g)
    return _view(g)


@app.post("/games/{gid}/positions")
def update_positions(gid: str, body: PositionUpdate):
    g = _game(gid)
    if len({item.index for item in body.positions}) != 11:
        raise HTTPException(422, "Each of the eleven slots needs one position")
    ordered = sorted(body.positions, key=lambda item: item.index)
    if [item.index for item in ordered] != list(range(11)):
        raise HTTPException(422, "Slot positions must include indices 0 through 10")
    # Prevent exact marker overlap while allowing close midfield/defensive lines.
    points = [(item.x, item.y) for item in ordered]
    for i, (x1, y1) in enumerate(points):
        for x2, y2 in points[i + 1:]:
            if (x1 - x2) ** 2 + (y1 - y2) ** 2 < 42:
                raise HTTPException(422, "Players must keep a little space between positions")
    g["positions"] = [{"index": item.index, "x": item.x, "y": item.y} for item in ordered]
    return _view(g)


@app.post("/games/{gid}/positions/reset")
def reset_positions(gid: str):
    g = _game(gid)
    g["positions"] = _default_positions(g["formation"], g["slots"])
    return _view(g)


@app.post("/games/{gid}/pick")
def pick(gid: str, body: Pick):
    g = _game(gid)
    if g["roll"] is None:
        raise HTTPException(409, "Roll first")
    player = next((p for p in g["roll"]["players"] if p["id"] == body.player_id), None)
    if not player:
        raise HTTPException(422, "Player is not in the current roll")
    if body.slot in g["xi"]:
        raise HTTPException(422, "Invalid or occupied slot")
    if g["slots"][body.slot] != player["pos"]:
        raise HTTPException(422, f"Slot needs a {g['slots'][body.slot]}")
    if g["budget"] is not None:
        left = g["budget"] - sum(p["price"] for p in g["xi"].values()) - player["price"]
        if left < (10 - len(g["xi"])):  # keep at least 1m for each remaining slot
            raise HTTPException(422, "Not enough budget for this player")
    g["xi"][body.slot] = player
    g["roll"] = None
    return _view(g)


@app.post("/games/{gid}/simulate")
def simulate(gid: str):
    g = _game(gid)
    if len(g["xi"]) < 11:
        raise HTTPException(409, "Complete your XI first")
    from .data import Player
    xi = [
        Player(g["xi"][index]["id"], g["xi"][index]["name"], g["xi"][index]["pos"],
               g["xi"][index]["rating"], g["xi"][index].get("rating_source", "EA FC 27"),
               g["xi"][index].get("rating_estimated", False), g["xi"][index].get("origin_team"))
        for index in range(11)
    ]
    rng = random.Random(g["seed"] + 1)  # same daily seed => same draw sequence for everyone
    draft_cost = sum(p["price"] for p in g["xi"].values())
    return simulate_tournament(
        rng, xi, g["style"], SQUADS, g["formation"], g["budget"], draft_cost,
        difficulty=g["difficulty"], mode=g["mode"],
        tactics={"pressing": g["pressing"], "build_up": g["build_up"]},
        slot_positions=g["positions"], team_name=g["team_name"],
    )


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(Path(__file__).resolve().parent.parent / "static" / "index.html")
