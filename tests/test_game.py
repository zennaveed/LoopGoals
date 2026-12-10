from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.data import load_squads

FIXTURE = Path(__file__).parent / "fixtures" / "sample.json"


@pytest.fixture(autouse=True)
def install_test_squads():
    main.SQUADS = load_squads(FIXTURE)
    main.GAMES.clear()
    main.DATA_META = {"season": "TEST", "updated_at": "2026-01-01T00:00:00+00:00", "team_rank_method": "test index"}
    main.DATA_ERROR = None
    yield
    main.GAMES.clear()


@pytest.fixture
def client():
    return TestClient(main.app)


def test_full_game(client):
    game = client.post("/games", json={"formation": "4-3-3", "budget": None}).json()
    gid = game["id"]
    for slot in game["slots"]:
        roll = client.post(f"/games/{gid}/roll")
        assert roll.status_code == 200
        players = roll.json()["current_roll"]["players"]
        candidates = [p for p in players if p["pos"] == slot["pos"]]
        assert candidates, f"No {slot['pos']} in the rolled squad"
        best = max(candidates, key=lambda p: p["rating"])
        picked = client.post(
            f"/games/{gid}/pick",
            json={"player_id": best["id"], "slot": slot["index"]},
        )
        assert picked.status_code == 200

    state = client.post(f"/games/{gid}/simulate")
    assert state.status_code == 200
    result = state.json()
    assert result["matches"]
    assert "result" in result


def test_simulation_shape():
    from app.engine import simulate_tournament
    import random

    squads = load_squads(FIXTURE)
    first = squads[0].players
    xi = [next(p for p in first if p.pos == "GK")]
    xi += [p for p in first if p.pos == "DEF"][:4]
    xi += [p for p in first if p.pos == "MID"][:3]
    xi += [p for p in first if p.pos == "FWD"][:3]
    out = simulate_tournament(random.Random(3), xi, "balanced", squads)
    assert out["matches"]
    assert "result" in out
    assert all("momentum" not in match for match in out["matches"])
    assert [match["match_number"] for match in out["matches"]] == list(range(1, len(out["matches"]) + 1))
    for match in out["matches"]:
        assert match["opponent_info"]["name"]
        assert match["opponent_info"]["players"]
        assert match["user_info"]["players"]
        assert len(match["events"]) == match["gf"] + match["ga"]
        assert [event["minute"] for event in match["events"]] == sorted(event["minute"] for event in match["events"])
        assert sum(event["side"] == "home" for event in match["events"]) == match["gf"]
        assert sum(event["side"] == "away" for event in match["events"]) == match["ga"]


def test_meta_and_rankings(client):
    meta = client.get("/meta").json()
    assert meta["data_ready"] is True
    assert meta["squads"] == 12
    ranking = client.get("/rankings").json()
    assert len(ranking["items"]) == 12
    assert ranking["items"][0]["rank"] == 1


def test_game_requires_data_when_empty(client):
    main.SQUADS = []
    response = client.post("/games", json={})
    assert response.status_code == 503


def test_tournament_stats_player_leaders_and_achievements():
    from app.engine import simulate_tournament
    import random

    squads = load_squads(FIXTURE)
    first = squads[0].players
    xi = [next(p for p in first if p.pos == "GK")]
    xi += [p for p in first if p.pos == "DEF"][:4]
    xi += [p for p in first if p.pos == "MID"][:3]
    xi += [p for p in first if p.pos == "FWD"][:3]
    out = simulate_tournament(random.Random(13), xi, "balanced", squads, budget=600, draft_cost=510)

    assert out["stats"]["matches_played"] == len(out["matches"])
    assert out["stats"]["wins"] + out["stats"]["draws"] + out["stats"]["losses"] == len(out["matches"])
    assert out["stats"]["goals_for"] == out["goals_for"]
    assert out["stats"]["goals_against"] == out["goals_against"]
    assert out["stats"]["clean_sheets"] <= len(out["matches"])
    assert out["player_stats"]
    assert all({"goals", "assists", "appearances", "man_of_match"}.issubset(p) for p in out["player_stats"])
    assert all("stats" in m and "man_of_match" in m for m in out["matches"])
    for match in out["matches"]:
        for event in match["events"]:
            assert "assist" in event and "player_id" in event
        assert match["stats"]["home"]["possession"] + match["stats"]["away"]["possession"] == 100
    assert all({"id", "name", "description", "icon", "xp"}.issubset(a) for a in out["achievements"])


def test_player_photo_route_uses_lookup_fallback(monkeypatch, client):
    async def fake_lookup(name):
        return {"photo_url": None, "source": None}

    monkeypatch.setattr(main, "lookup_player_photo", fake_lookup)
    response = client.get("/api/player-photo", params={"name": "Unknown Player"})
    assert response.status_code == 200
    assert response.json() == {"name": "Unknown Player", "photo_url": None, "source": None}


def test_daily_challenge_has_shared_fixed_conditions(client):
    payload = {
        "mode": "daily", "formation": "3-5-2", "style": "attacking",
        "difficulty": "legendary", "budget": 900,
    }
    one = client.post("/games", json=payload).json()
    two = client.post("/games", json=payload).json()
    assert one["formation"] == "4-3-3"
    assert one["style"] == "balanced"
    assert one["difficulty"] == "standard"
    assert one["budget"] == 600
    roll_one = client.post(f"/games/{one['id']}/roll").json()["current_roll"]
    roll_two = client.post(f"/games/{two['id']}/roll").json()["current_roll"]
    assert roll_one["team"] == roll_two["team"]
    assert [p["id"] for p in roll_one["players"]] == [p["id"] for p in roll_two["players"]]


def test_almanac_hides_ratings_prices_and_power_from_draft_view(client):
    game = client.post("/games", json={"mode": "almanac", "budget": 700}).json()
    assert game["rating_hidden"] is True
    assert game["budget"] is None
    rolled = client.post(f"/games/{game['id']}/roll").json()
    assert "power_index" not in rolled["current_roll"]
    assert "squad_rank" not in rolled["current_roll"]
    assert all("rating" not in p and "price" not in p for p in rolled["current_roll"]["players"])
    player = next(p for p in rolled["current_roll"]["players"] if p["pos"] == "GK")
    picked = client.post(f"/games/{game['id']}/pick", json={"player_id": player["id"], "slot": 0})
    assert picked.status_code == 200
    assert "rating" not in picked.json()["slots"][0]["player"]


def test_difficulty_and_broadcast_incidents_are_included():
    from app.engine import simulate_tournament
    import random

    squads = load_squads(FIXTURE)
    first = squads[0].players
    xi = [next(p for p in first if p.pos == "GK")]
    xi += [p for p in first if p.pos == "DEF"][:4]
    xi += [p for p in first if p.pos == "MID"][:3]
    xi += [p for p in first if p.pos == "FWD"][:3]
    out = simulate_tournament(random.Random(17), xi, "balanced", squads, difficulty="legendary", mode="almanac")
    assert out["difficulty"] == "legendary"
    assert out["mode"] == "almanac"
    assert all(2 <= len(m["broadcast_events"]) <= 5 for m in out["matches"])
    assert all(e["type"] in {"chance", "save", "corner", "yellow", "offside"} for m in out["matches"] for e in m["broadcast_events"])


def test_every_formation_has_eleven_valid_slots(client):
    from app.engine import FORMATIONS

    for name, positions in FORMATIONS.items():
        game = client.post("/games", json={"formation": name, "budget": None})
        assert game.status_code == 200, name
        payload = game.json()
        assert payload["formation"] == name
        assert len(payload["slots"]) == 11
        assert len(payload["positions"]) == 11
        assert [slot["pos"] for slot in payload["slots"]] == positions
        assert [slot["index"] for slot in payload["slots"]] == list(range(11))


def test_manual_positions_and_reset_shape(client):
    game = client.post("/games", json={"formation": "4-2-3-1", "budget": None}).json()
    gid = game["id"]
    original = game["positions"]
    adjusted = [dict(point) for point in original]
    adjusted[0]["x"] = min(95, adjusted[0]["x"] + 4)
    response = client.post(f"/games/{gid}/positions", json={"positions": adjusted})
    assert response.status_code == 200
    assert response.json()["positions"][0]["x"] == adjusted[0]["x"]

    reset = client.post(f"/games/{gid}/positions/reset")
    assert reset.status_code == 200
    assert reset.json()["positions"] == original


def test_tactics_are_saved_and_invalid_tactics_are_rejected(client):
    game = client.post("/games", json={
        "formation": "3-4-3", "pressing": "high", "build_up": "direct", "budget": None,
    })
    assert game.status_code == 200
    assert game.json()["tactics"] == {"style": "balanced", "pressing": "high", "build_up": "direct"}

    invalid = client.post("/games", json={"pressing": "ultra", "budget": None})
    assert invalid.status_code == 422


def test_penalty_shootouts_always_resolve_and_scores_match_kicks():
    import random
    from app.engine import _penalty_shootout, line_strength

    squads = load_squads(FIXTURE)
    players = list(squads[0].players)
    xi = [next(p for p in players if p.pos == "GK")]
    xi += [p for p in players if p.pos == "DEF"][:4]
    xi += [p for p in players if p.pos == "MID"][:3]
    xi += [p for p in players if p.pos == "FWD"][:3]
    strength = line_strength(xi)
    for seed in range(250):
        result = _penalty_shootout(random.Random(seed), xi, players, strength, line_strength(players))
        assert result["home_score"] != result["away_score"]
        assert sum(k["side"] == "home" and k["scored"] for k in result["kicks"]) == result["home_score"]
        assert sum(k["side"] == "away" and k["scored"] for k in result["kicks"]) == result["away_score"]
        assert result["winner"] == ("home" if result["home_score"] > result["away_score"] else "away")


def test_frontend_exposes_readable_match_controls_and_no_momentum_graph():
    html = (Path(__file__).parents[1] / "static" / "index.html").read_text(encoding="utf-8")
    assert 'id="themeToggle"' not in html
    assert 'data-theme="dark"' not in html
    assert 'id="resetShape"' in html
    assert 'id="goalScore"' in html
    assert 'role="log" aria-live="polite"' in html
    assert "momentumGraphSVG" not in html
    assert "momentum-card" not in html
    assert "momentum" not in html.lower()
    assert 'id="teamName"' in html
    assert 'id="draftTitle"' in html


def test_autoplay_uses_the_active_fixture_index_and_can_be_stopped_between_phases():
    html = (Path(__file__).parents[1] / "static" / "index.html").read_text(encoding="utf-8")
    live_render = html.split("function renderLiveMatch(index,autoplay=false){", 1)[1].split("function startLiveClock", 1)[0]
    minute_handler = html.split("function processLiveMinute(){", 1)[1].split("function setSpeed", 1)[0]
    phase_review = html.split("function renderPhaseReview(nextIndex,autoplay=false){", 1)[1].split("function renderPreMatch", 1)[0]
    assert "matchIndex=index;" in live_render
    assert "liveState={index,match:m" in live_render
    assert "completeMatchPresentation(liveState.index)" in minute_handler
    assert "runPenaltyShootout(liveState.match.shootout,liveState.index)" in minute_handler
    assert "matchIndex" not in minute_handler
    assert "autoPlayToken" in html
    assert 'id="stopPhaseAutoplay"' in phase_review or 'stopPhaseAutoplay' in phase_review


def test_phase_review_data_includes_campaign_table_and_knockout_bracket():
    from app.engine import simulate_tournament, _knockout_bracket
    import random

    squads = load_squads(FIXTURE)
    first = squads[0].players
    xi = [next(p for p in first if p.pos == "GK")]
    xi += [p for p in first if p.pos == "DEF"][:4]
    xi += [p for p in first if p.pos == "MID"][:3]
    xi += [p for p in first if p.pos == "FWD"][:3]
    result = simulate_tournament(random.Random(101), xi, "attacking", squads, difficulty="casual")
    assert result["league_table"]
    assert result["league_table_note"].startswith("Simulated campaign table")
    user_row = next(row for row in result["league_table"] if row["is_user"])
    league_matches = [m for m in result["matches"] if m["stage"] == "League phase"]
    assert user_row["played"] == len(league_matches) == 8
    assert user_row["points"] == result["points_league_phase"]
    assert user_row["gd"] == sum(m["gf"] - m["ga"] for m in league_matches)

    synthetic_matches = [
        {"stage": "Round of 16", "gf": 2, "ga": 1, "leg": 1, "opponent_info": {"name": "Club A"}},
        {"stage": "Round of 16", "gf": 1, "ga": 1, "leg": 2, "opponent_info": {"name": "Club A"}},
        {"stage": "Quarter-final", "gf": 0, "ga": 1, "leg": 1, "opponent_info": {"name": "Club B"}},
        {"stage": "Quarter-final", "gf": 2, "ga": 0, "leg": 2, "opponent_info": {"name": "Club B"}},
    ]
    bracket = _knockout_bracket(synthetic_matches)
    assert [r["stage"] for r in bracket] == ["Round of 16", "Quarter-final"]
    assert bracket[0]["aggregate_for"] == 3 and bracket[0]["aggregate_against"] == 2
    assert bracket[0]["user_advanced"] is True
    assert bracket[1]["user_advanced"] is True


def test_custom_team_name_is_returned_and_used_in_campaign(client):
    game = client.post("/games", json={"team_name": "Blue Comets", "budget": None}).json()
    assert game["team_name"] == "Blue Comets"
    gid = game["id"]
    for slot in game["slots"]:
        rolled = client.post(f"/games/{gid}/roll").json()
        candidates = [p for p in rolled["current_roll"]["players"] if p["pos"] == slot["pos"]]
        player = max(candidates, key=lambda p: p["rating"])
        picked = client.post(f"/games/{gid}/pick", json={"player_id": player["id"], "slot": slot["index"]})
        assert picked.status_code == 200
    result = client.post(f"/games/{gid}/simulate").json()
    assert result["team_name"] == "Blue Comets"
    assert all(match["user_info"]["name"] == "Blue Comets" for match in result["matches"])
    user_row = next(row for row in result["league_table"] if row["is_user"])
    assert user_row["team"] == "Blue Comets"
    for round_data in result["knockout_bracket"]:
        if round_data["user_advanced"]:
            assert round_data["winner"] == "Blue Comets"

def test_team_name_validation_trims_and_rejects_blank_names(client):
    valid = client.post("/games", json={"team_name": "  North Stars  "})
    assert valid.status_code == 200
    assert valid.json()["team_name"] == "North Stars"
    invalid = client.post("/games", json={"team_name": "   "})
    assert invalid.status_code == 422
    too_long = client.post("/games", json={"team_name": "X" * 25})
    assert too_long.status_code == 422
