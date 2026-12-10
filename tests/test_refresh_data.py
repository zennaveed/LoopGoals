import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.data import snapshot_is_stale
from scripts.refresh_data import (
    DEFAULT_ESTIMATED_RATING,
    enrich_squads,
    parse_uefa_squad_page,
    parse_uefa_team_index,
)


def test_parse_team_index_uses_club_squad_urls():
    html = '''
    <html><body>
      <a href="/uefachampionsleague/clubs/50101--club-one/">Club One</a>
      <a href="/uefachampionsleague/clubs/50101--club-one/squad/">Squad list</a>
      <a href="/uefachampionsleague/clubs/50102--club-two/squad/">Squad list</a>
      <a href="/uefachampionsleague/clubs/teams/">Teams</a>
    </body></html>
    '''
    teams = parse_uefa_team_index(html)
    assert len(teams) == 2
    assert teams[0]["url"].endswith("50101--club-one/squad/")
    assert teams[1]["url"].endswith("50102--club-two/squad/")


def test_parse_squad_page_positions_and_display_names():
    html = '''
    <html><body>
      <h1>Club One FC Squad UEFA Competition 2026/27</h1>
      <h2>Goalkeepers</h2>
      <a href="/uefachampionsleague/clubs/players/111--alex-keeper/">Alex Keeper Keeper ENG</a>
      <h2>Defenders</h2>
      <a href="/uefachampionsleague/clubs/players/222--ben-defender/">Ben Defender Defender ESP</a>
      <h2>Midfielders</h2>
      <a href="/uefachampionsleague/clubs/players/333--chris-mid/">Chris Mid Mid FRA</a>
      <h2>Forwards</h2>
      <a href="/uefachampionsleague/clubs/players/444--dan-forward/">Dan Forward Forward ITA</a>
    </body></html>
    '''
    squad = parse_uefa_squad_page(
        html,
        "https://www.uefa.com/uefachampionsleague/clubs/50101--club-one/squad/",
        "Club One",
    )
    assert squad["team"] == "Club One FC"
    assert [(p["name"], p["pos"]) for p in squad["players"]] == [
        ("Alex Keeper", "GK"),
        ("Ben Defender", "DEF"),
        ("Chris Mid", "MID"),
        ("Dan Forward", "FWD"),
    ]


def test_enrichment_marks_unmatched_ratings_as_estimated():
    squads = [{
        "team_id": "club-one", "team": "Club One", "season": "2026/27",
        "players": [
            {"name": "Known Player", "pos": "FWD"},
            {"name": "Unknown Player", "pos": "MID"},
        ],
    }]
    ratings = {"knownplayer": {"id": "fc27-1", "rating": 88, "position": "ST", "club": "Club One"}}
    enriched, missing = enrich_squads(squads, ratings)
    assert missing == 1
    assert enriched[0]["players"][0]["rating"] == 88
    assert enriched[0]["players"][1]["rating"] == DEFAULT_ESTIMATED_RATING
    assert enriched[0]["players"][1]["rating_estimated"] is True
    assert enriched[0]["squad_rank"] == 1


def test_snapshot_freshness(tmp_path: Path):
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps({"updated_at": datetime.now(timezone.utc).isoformat()}))
    assert snapshot_is_stale(path, max_age_hours=24) is False
    path.write_text(json.dumps({"updated_at": (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()}))
    assert snapshot_is_stale(path, max_age_hours=24) is True
    assert snapshot_is_stale(tmp_path / "missing.json") is True
