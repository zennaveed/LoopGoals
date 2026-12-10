"""Build the local LoopGoals data snapshot from public football data pages.

Sources
-------
* UEFA's 2026/27 squad-change tracker supplies the current participating clubs.
* UEFA club squad pages supply registered players and position groups.
* EA's public FC 27 ratings endpoint supplies base-card overall ratings.

The app only reads the generated local JSON file. It never needs live services
while a game is being played.
"""
from __future__ import annotations

import argparse
import asyncio
import difflib
import json
import re
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "squads.json"
SEASON = "2026/27"
UEFA_TEAMS_URL = (
    "https://www.uefa.com/uefachampionsleague/news/"
    "02a9-219e9aa80aca-6e098354bac0-1000--"
    "uefa-champions-league-2026-27-squad-changes/"
)
EA_API = "https://drop-api.ea.com/rating/ea-sports-fc"
EA_REFERRER = "https://www.ea.com/games/ea-sports-fc/ratings"
DEFAULT_ESTIMATED_RATING = 66
POSITION_HEADINGS = {
    "goalkeepers": "GK",
    "goalkeeper": "GK",
    "defenders": "DEF",
    "defender": "DEF",
    "midfielders": "MID",
    "midfielder": "MID",
    "forwards": "FWD",
    "forward": "FWD",
    "strikers": "FWD",
}
HEADERS = {
    "User-Agent": "CleanSheetXI/0.2 (data refresh; non-commercial prototype)",
    "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
}


def normalise(value: str) -> str:
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = value.casefold()
    return re.sub(r"[^a-z0-9]+", "", value)


def _clean_player_name(anchor: Any) -> str:
    """Extract and normalize a player name from a UEFA player link."""
    text = ""
    for attr in ("aria-label", "title", "data-player-name", "data-name"):
        val = anchor.get(attr)
        if val and len(val.strip()) > 2:
            text = val
            break

    # Prefer common semantic name spans if UEFA exposes them.
    if not text:
        for selector in (".player-name", ".name", "[data-testid*=player-name]"):
            node = anchor.select_one(selector)
            if node:
                candidate = node.get_text(" ", strip=True)
                if candidate:
                    text = candidate
                    break

    if not text:
        text = anchor.get_text(" ", strip=True)

    text = re.sub(r"\s+", " ", text).strip()
    text = text.replace("*", " ")  # UEFA uses an asterisk to mark List B players.
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+[A-Z]{3}$", "", text)  # trailing nationality code
    parts = text.split()

    # UEFA may render a full name followed by a repeated display surname or name.
    for size in range(min(4, len(parts) // 2), 0, -1):
        if [normalise(x) for x in parts[-size:]] == [normalise(x) for x in parts[-2 * size:-size]]:
            parts = parts[:-size]
            break

    # Also handle patterns such as "Răzvan Marin R. Marin".
    if len(parts) >= 4 and len(parts[-2].rstrip(".")) == 1 and normalise(parts[-1]) == normalise(parts[1]):
        parts = parts[:-2]
    return " ".join(parts).strip()


def parse_uefa_team_index(html: str, base_url: str = UEFA_TEAMS_URL) -> list[dict[str, str]]:
    """Return club names and squad URLs from UEFA's current squad-change tracker."""
    soup = BeautifulSoup(html, "html.parser")
    teams: list[dict[str, str]] = []
    seen: set[str] = set()
    for anchor in soup.select('a[href*="/clubs/"]'):
        href = urljoin(base_url, anchor.get("href", "")).split("?", 1)[0]
        # Restrict to actual club-id routes so unrelated UEFA navigation links
        # cannot accidentally become draftable teams.
        club_match = re.search(r"/clubs/(\d+)--([^/]+)(?:/squad)?/?$", href)
        if not club_match:
            continue
        club_id, slug = club_match.groups()
        href = f"https://www.uefa.com/uefachampionsleague/clubs/{club_id}--{slug}/squad/"
        key = normalise(club_id)
        if key in seen:
            continue
        seen.add(key)
        label = re.sub(r"\s+", " ", anchor.get_text(" ", strip=True)).strip()
        if label and label.casefold() not in {"squad", "squad list", "view squad"}:
            # Article labels are sometimes short display names; the squad page
            # heading is used later as the canonical game-facing club name.
            name = label
        else:
            name = slug.replace("-", " ").title()
        teams.append({"team": name, "url": href})
    if not teams:
        raise RuntimeError("UEFA team index could not be parsed (no club squad links found).")
    return teams


def parse_uefa_squad_page(html: str, url: str, fallback_team: str) -> dict[str, Any]:
    """Parse a UEFA club squad page into players grouped by position."""
    soup = BeautifulSoup(html, "html.parser")
    h1 = soup.find("h1")
    heading = h1.get_text(" ", strip=True) if h1 else ""
    team = re.sub(r"\s+Squad\s+UEFA.*$", "", heading, flags=re.I).strip()
    team = team or fallback_team

    players: list[dict[str, str]] = []
    current_pos: str | None = None
    for node in soup.find_all(["h2", "h3", "h4", "a"]):
        if node.name in {"h2", "h3", "h4"}:
            label = re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip().casefold()
            current_pos = POSITION_HEADINGS.get(label)
            continue
        if current_pos is None:
            continue
        href = node.get("href", "")
        if "/player/" not in href and "/players/" not in href:
            continue
        name = _clean_player_name(node)
        if len(name) < 2 or name.casefold() in {"player", "squad"}:
            continue
        players.append({"name": name, "pos": current_pos})

    # UEFA has, at times, rendered the roster as tables without semantic
    # heading tags. This fallback uses the text order of position headings.
    if not players:
        text = soup.get_text("\n", strip=True)
        current_pos = None
        for line in text.splitlines():
            key = line.strip().casefold()
            if key in POSITION_HEADINGS:
                current_pos = POSITION_HEADINGS[key]
            elif current_pos and line.strip():
                # Avoid trying to infer names from the large stats headings.
                m = re.search(r"(?:\d+\s+)?([A-ZÀ-Þ][^\n]{2,50}?)\s+[A-Z]{3}\s+\d{1,2}\b", line.strip())
                if m:
                    players.append({"name": m.group(1).strip(), "pos": current_pos})

    # Deduplicate by player name and position.
    unique: dict[tuple[str, str], dict[str, str]] = {}
    for p in players:
        unique[(normalise(p["name"]), p["pos"])] = p
    players = list(unique.values())
    if not players:
        raise RuntimeError(f"No players parsed from UEFA squad page: {url}")

    team_id_match = re.search(r"/clubs/(\d+)--", url)
    slug_match = re.search(r"/clubs/\d+--([^/]+)/", url)
    team_id = team_id_match.group(1) if team_id_match else (slug_match.group(1) if slug_match else normalise(team))
    return {"team_id": str(team_id), "team": team, "season": SEASON, "players": players, "source_url": url}


async def fetch_text(client: httpx.AsyncClient, url: str, *, headers: dict | None = None) -> str:
    response = await client.get(url, headers=headers)
    response.raise_for_status()
    return response.text


async def fetch_uefa_squads(client: httpx.AsyncClient) -> list[dict[str, Any]]:
    index_html = await fetch_text(client, UEFA_TEAMS_URL)
    teams = parse_uefa_team_index(index_html)
    semaphore = asyncio.Semaphore(6)

    async def one(team: dict[str, str]) -> dict[str, Any]:
        async with semaphore:
            html = await fetch_text(client, team["url"])
            return parse_uefa_squad_page(html, team["url"], team["team"])

    # UEFA page order is preserved, which makes refreshes deterministic.
    return await asyncio.gather(*(one(team) for team in teams))


async def _fetch_ea_page(
    client: httpx.AsyncClient, offset: int, *, fc27: bool = True, retries: int = 3
) -> dict[str, Any]:
    params = {"locale": "en", "limit": 100, "offset": offset, "_e": "fc27" if fc27 else "default"}
    headers = {"Accept": "application/json"}
    if fc27:
        headers["drop-referrer"] = EA_REFERRER
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            response = await client.get(EA_API, params=params, headers=headers)
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload.get("items"), list):
                raise RuntimeError("EA ratings response did not contain an items list")
            return payload
        except Exception as exc:  # retry transient rate and CDN failures
            last_error = exc
            if attempt < retries:
                await asyncio.sleep(0.4 * (2 ** attempt))
    raise RuntimeError(f"EA ratings page offset {offset} failed: {last_error}")


async def fetch_ea_ratings(client: httpx.AsyncClient) -> tuple[dict[str, dict[str, Any]], int]:
    # EA's public rating endpoint uses both this query edition and referrer
    # header to select FC 27 rather than the cached default edition.
    first = await _fetch_ea_page(client, 0, fc27=True)
    total = int(first.get("totalItems") or 0)
    if total <= len(first["items"]):
        if total == 0:
            raise RuntimeError("EA ratings response did not include a usable totalItems value")
        # A smaller dataset can still be legitimate; the pagination below is empty.
        total = len(first["items"])
    offsets = list(range(100, total, 100))
    semaphore = asyncio.Semaphore(5)

    async def page(offset: int) -> dict[str, Any]:
        async with semaphore:
            return await _fetch_ea_page(client, offset)

    rest = await asyncio.gather(*(page(offset) for offset in offsets))
    items = list(first["items"])
    for payload in rest:
        items.extend(payload["items"])

    ratings: dict[str, dict[str, Any]] = {}
    for item in items:
        if (item.get("gender") or {}).get("id", 0) == 1:
            continue  # men's squads only for this MVP
        rating = item.get("overallRating")
        pos = item.get("position") or {}
        name = item.get("commonName") or f"{item.get('firstName', '')} {item.get('lastName', '')}".strip()
        if not name or rating is None:
            continue
        record = {
            "id": str(item.get("id", "")),
            "rating": int(rating),
            "position": pos.get("shortLabel", ""),
            "club": (item.get("team") or {}).get("label", ""),
        }
        # Keep the highest-rated record for duplicate card entries.
        for key in {normalise(name), normalise(f"{item.get('firstName', '')} {item.get('lastName', '')}".strip())}:
            if key and (key not in ratings or record["rating"] > ratings[key]["rating"]):
                ratings[key] = record
    if len(ratings) < 100:
        raise RuntimeError(f"EA FC 27 returned only {len(ratings)} usable player ratings")
    return ratings, total


def find_rating(name: str, ratings: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    key = normalise(name)
    if key in ratings:
        return ratings[key]
    # Only use a high fuzzy threshold to avoid assigning the wrong player's OVR.
    match = difflib.get_close_matches(key, ratings.keys(), n=1, cutoff=0.93)
    return ratings[match[0]] if match else None


def enrich_squads(raw_squads: list[dict[str, Any]], ratings: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    missing = 0
    for squad in raw_squads:
        enriched = []
        for index, player in enumerate(squad["players"]):
            matched = find_rating(player["name"], ratings)
            if matched:
                rating = matched["rating"]
                rating_source = "EA FC 27"
                estimated = False
                ea_id = matched["id"]
            else:
                rating = DEFAULT_ESTIMATED_RATING
                rating_source = "Estimated baseline — not found in EA FC 27 base ratings"
                estimated = True
                ea_id = None
                missing += 1
            enriched.append({
                "id": f'{squad["team_id"]}-{SEASON.replace("/", "-")}-{index}',
                "name": player["name"],
                "pos": player["pos"],
                "rating": rating,
                "rating_source": rating_source,
                "rating_estimated": estimated,
                "ea_id": ea_id,
            })
        squad["players"] = enriched
        # Build a position-balanced 4-3-3 starting XI instead of simply taking
        # the eleven highest-rated players (which could otherwise be all forwards).
        by_position = {
            pos: sorted((p for p in enriched if p["pos"] == pos), key=lambda p: p["rating"], reverse=True)
            for pos in ("GK", "DEF", "MID", "FWD")
        }
        best_xi = (
            by_position["GK"][:1]
            + by_position["DEF"][:4]
            + by_position["MID"][:3]
            + by_position["FWD"][:3]
        )
        selected_ids = {p["id"] for p in best_xi}
        if len(best_xi) < 11:
            best_xi.extend(
                p for p in sorted(enriched, key=lambda p: p["rating"], reverse=True)
                if p["id"] not in selected_ids
            )
            best_xi = best_xi[:11]
        top_18 = sorted((p["rating"] for p in enriched), reverse=True)[:18]
        squad["starting_xi_rating"] = round(
            sum(p["rating"] for p in best_xi) / max(1, len(best_xi)), 1
        )
        squad["squad_rating"] = round(sum(top_18) / max(1, len(top_18)), 1)
        squad["power_index"] = round(0.7 * squad["starting_xi_rating"] + 0.3 * squad["squad_rating"], 1)
        squad["estimated_players"] = sum(1 for p in enriched if p["rating_estimated"])
        squad["matched_players"] = len(enriched) - squad["estimated_players"]

    raw_squads.sort(key=lambda s: (s["power_index"], s["team"].casefold()), reverse=True)
    for rank, squad in enumerate(raw_squads, start=1):
        squad["squad_rank"] = rank
    return raw_squads, missing


async def build_snapshot() -> dict[str, Any]:
    timeout = httpx.Timeout(40.0, connect=20.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers=HEADERS) as client:
        squads_task = asyncio.create_task(fetch_uefa_squads(client))
        ratings_task = asyncio.create_task(fetch_ea_ratings(client))
        raw_squads, (ratings, ea_total) = await asyncio.gather(squads_task, ratings_task)

    if len(raw_squads) != 36:
        raise RuntimeError(f"Expected all 36 current UEFA clubs, but only parsed {len(raw_squads)}")
    for squad in raw_squads:
        positions = {player["pos"] for player in squad["players"]}
        if len(squad["players"]) < 15 or not {"GK", "DEF", "MID", "FWD"}.issubset(positions):
            raise RuntimeError(f"The squad data for {squad['team']} looks incomplete; snapshot not written")
    squads, missing = enrich_squads(raw_squads, ratings)
    total_players = sum(len(s["players"]) for s in squads)
    return {
        "season": SEASON,
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "squad_source": UEFA_TEAMS_URL,
        "ratings_source": EA_API,
        "ratings_edition": "EA SPORTS FC 27 base ratings",
        "rating_note": "EA base-card ratings are game ratings, not live real-world performance scores.",
        "team_rank_method": "Weighted squad index: 70% best available 4-3-3 XI average (1 GK, 4 DEF, 3 MID, 3 FWD) + 30% top-18 average.",
        "expected_clubs": 36,
        "ea_player_records_seen": ea_total,
        "players": total_players,
        "estimated_players": missing,
        "squads": squads,
    }


def refresh_data() -> dict[str, Any]:
    snapshot = asyncio.run(build_snapshot())
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp_file = DATA_FILE.with_suffix(".json.tmp")
    temp_file.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_file.replace(DATA_FILE)  # atomic replacement; do not destroy last good cache
    print(
        f"Saved {len(snapshot['squads'])} clubs and {snapshot['players']} players "
        f"({snapshot['estimated_players']} estimated ratings) to {DATA_FILE}"
    )
    return snapshot


def main() -> int:
    parser = argparse.ArgumentParser(description="Refresh LoopGoals current squads and ratings")
    parser.add_argument("--season", default=SEASON, help="Season to refresh (current build: 2026/27)")
    args = parser.parse_args()
    if args.season != SEASON:
        parser.error(f"This MVP currently supports {SEASON}; received {args.season}")
    try:
        refresh_data()
    except Exception as exc:
        print(f"Data refresh failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
