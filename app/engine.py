"""Draft + tournament simulation. Pure functions, no web code."""
from __future__ import annotations

import math
import random
from collections import Counter, defaultdict
from .data import Player, Squad

FORMATION_COUNTS = {
    "4-3-3": (4, 3, 3),
    "4-4-2": (4, 4, 2),
    "3-5-2": (3, 5, 2),
    "4-2-3-1": (4, 5, 1),
    "4-1-4-1": (4, 5, 1),
    "3-4-3": (3, 4, 3),
    "5-3-2": (5, 3, 2),
    "5-4-1": (5, 4, 1),
    "4-5-1": (4, 5, 1),
    "3-6-1": (3, 6, 1),
    "4-3-2-1": (4, 5, 1),
}
FORMATIONS = {
    name: ["GK"] + ["DEF"] * counts[0] + ["MID"] * counts[1] + ["FWD"] * counts[2]
    for name, counts in FORMATION_COUNTS.items()
}
STYLES = {"attacking": (2, -2), "balanced": (0, 0), "defensive": (-2, 2)}
PRESSING = {"low", "balanced", "high"}
BUILD_UP = {"counter", "balanced", "possession", "direct"}
# Opponent tuning plus per-team matchday form create a wider range of outcomes.
# Higher levels strengthen opponents without changing the real ratings shown in scouting.
DIFFICULTIES = {
    "casual": {"attack_boost": -0.10, "defence_boost": -0.08, "form_swing": 2.5},
    "standard": {"attack_boost": 0.00, "defence_boost": 0.00, "form_swing": 4.5},
    "elite": {"attack_boost": 0.08, "defence_boost": 0.06, "form_swing": 6.5},
    "legendary": {"attack_boost": 0.16, "defence_boost": 0.12, "form_swing": 8.5},
}
BASE_GOALS = 1.4
MAX_REROLLS = 3
PERFECT_MATCHES = 15
OPPONENT_FORMATION = ["GK"] + ["DEF"] * 4 + ["MID"] * 3 + ["FWD"] * 3
SCORER_WEIGHT = {"FWD": 6, "MID": 3, "DEF": 1, "GK": 0}


def poisson(rng: random.Random, lam: float) -> int:
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def _avg(vals, default=60.0):
    return sum(vals) / len(vals) if vals else default


def line_strength(players: list[Player], style: str = "balanced", tactics: dict | None = None) -> dict:
    by = lambda pos: sorted((p.rating for p in players if p.pos == pos), reverse=True)
    gk, df, md, fw = by("GK")[:1], by("DEF")[:5], by("MID")[:6], by("FWD")[:3]
    att = 0.6 * _avg(fw) + 0.4 * _avg(md)
    dfn = 0.5 * _avg(df) + 0.3 * _avg(gk) + 0.2 * _avg(md)
    a_bonus, d_bonus = STYLES[style]
    tactics = tactics or {}
    pressing = tactics.get("pressing", "balanced")
    build_up = tactics.get("build_up", "balanced")
    press_mod = {"low": (-0.8, 1.7), "balanced": (0.0, 0.0), "high": (2.0, -1.8)}.get(pressing, (0.0, 0.0))
    build_mod = {"counter": (1.6, -0.3), "balanced": (0.0, 0.0), "possession": (0.8, 0.8), "direct": (1.2, -0.7)}.get(build_up, (0.0, 0.0))
    club_counts = Counter(p.origin_team for p in players if getattr(p, "origin_team", None))
    chemistry_links = sum(count * (count - 1) // 2 for count in club_counts.values())
    chemistry_bonus = min(3.0, chemistry_links * 0.45)
    return {
        "att": round(att + a_bonus + press_mod[0] + build_mod[0] + chemistry_bonus * 0.55, 1),
        "dfn": round(dfn + d_bonus + press_mod[1] + build_mod[1] + chemistry_bonus * 0.45, 1),
        "chemistry": min(100, 50 + chemistry_links * 7),
        "chemistry_links": chemistry_links,
    }


def squad_strength(squad: Squad) -> dict:
    return line_strength(list(squad.players))


def _scorer(rng: random.Random, players: list[Player], fallback: str) -> dict:
    pool = [(p, SCORER_WEIGHT.get(p.pos, 0) * p.rating) for p in players if SCORER_WEIGHT.get(p.pos, 0)]
    if not pool:
        return {"player": fallback, "player_id": None, "pos": "FWD"}
    p = rng.choices([item[0] for item in pool], [item[1] for item in pool])[0]
    return {"player": p.name, "player_id": p.id, "pos": p.pos}


def _assist(rng: random.Random, players: list[Player], scorer_id: str | None) -> dict | None:
    if rng.random() > 0.68:
        return None
    candidates = [p for p in players if p.id != scorer_id and p.pos in {"DEF", "MID", "FWD"}]
    if not candidates:
        return None
    weights = [max(1, p.rating * (1.35 if p.pos == "MID" else 1.0 if p.pos == "FWD" else 0.65)) for p in candidates]
    p = rng.choices(candidates, weights=weights)[0]
    return {"name": p.name, "id": p.id}


def _starting_xi(players: tuple[Player, ...] | list[Player]) -> list[dict]:
    """Choose a best-available 4-3-3 for the opponent pre-match panel."""
    available = list(players)
    picked: list[Player] = []
    for pos in OPPONENT_FORMATION:
        candidates = sorted((p for p in available if p.pos == pos), key=lambda p: p.rating, reverse=True)
        if candidates:
            choice = candidates[0]
            picked.append(choice)
            available.remove(choice)
        elif available:
            choice = max(available, key=lambda p: p.rating)
            picked.append(choice)
            available.remove(choice)
    return [{"id": p.id, "name": p.name, "pos": p.pos, "rating": p.rating} for p in picked]


def _team_preview(squad: Squad, strength: dict) -> dict:
    return {
        "name": squad.team,
        "formation": "4-3-3",
        "season": squad.season,
        "rank": squad.squad_rank or None,
        "power_index": round(squad.power_index or (squad.starting_xi_rating or squad.squad_rating), 1),
        "squad_rating": round(squad.squad_rating, 1),
        "starting_xi_rating": round(squad.starting_xi_rating, 1),
        "attack": strength["att"],
        "defence": strength["dfn"],
        "players": _starting_xi(squad.players),
        "roster_size": len(squad.players),
    }


def _match_stats(rng: random.Random, home_goals: int, away_goals: int, me: dict, opp: dict) -> dict:
    """Create plausible broadcast-style match stats for the fictional simulation."""
    diff = me["att"] - opp["att"]
    possession_home = max(34, min(66, round(50 + diff * 0.42 + rng.uniform(-5, 5))))
    shots_home = max(home_goals, round(rng.gauss(10.8 + diff * 0.05, 2.5)))
    shots_away = max(away_goals, round(rng.gauss(10.8 - diff * 0.05, 2.5)))
    sot_home = min(shots_home, max(home_goals, round(shots_home * rng.uniform(0.29, 0.46))))
    sot_away = min(shots_away, max(away_goals, round(shots_away * rng.uniform(0.29, 0.46))))
    return {
        "home": {
            "possession": possession_home,
            "shots": shots_home,
            "shots_on_target": sot_home,
            "corners": rng.randint(2, 8),
            "pass_accuracy": rng.randint(78, 94),
        },
        "away": {
            "possession": 100 - possession_home,
            "shots": shots_away,
            "shots_on_target": sot_away,
            "corners": rng.randint(2, 8),
            "pass_accuracy": rng.randint(76, 93),
        },
    }


def _man_of_match(rng: random.Random, events: list[dict], home_xi: list[Player], away_xi: list[Player]) -> dict:
    contributions: dict[str, int] = defaultdict(int)
    for event in events:
        scorer_id = event.get("player_id")
        if scorer_id:
            contributions[scorer_id] += 5
        assist_id = event.get("assist_id")
        if assist_id:
            contributions[assist_id] += 3
    candidates = [(p, "home") for p in home_xi] + [(p, "away") for p in away_xi[:11]]
    if not candidates:
        return {"name": "Team performance", "side": "home", "rating": 7.0}
    p, side = max(candidates, key=lambda pair: pair[0].rating + contributions[pair[0].id] + rng.random() * 2)
    performance = min(10.0, round(6.2 + (p.rating - 65) * 0.07 + contributions[p.id] * 0.25 + rng.uniform(-0.3, 0.7), 1))
    return {"name": p.name, "player_id": p.id, "side": side, "rating": performance}


def _broadcast_incidents(rng: random.Random, home_xi: list[Player], away_xi: list[Player]) -> list[dict]:
    """Non-scoring moments used by the live event feed (shots, saves, bookings)."""
    incidents: list[dict] = []
    if not home_xi or not away_xi:
        return incidents
    templates = [
        ("chance", "BIG CHANCE", "tests the keeper, who gets down quickly."),
        ("save", "GREAT SAVE", "is denied by a sharp stop."),
        ("corner", "CORNER", "wins a corner after a dangerous attack."),
        ("yellow", "YELLOW CARD", "goes into the book after a late challenge."),
        ("offside", "OFFSIDE", "is caught beyond the last defender."),
    ]
    for _ in range(rng.randint(2, 5)):
        side = rng.choice(("home", "away"))
        players = home_xi if side == "home" else away_xi
        player = rng.choice(players)
        kind, label, detail = rng.choice(templates)
        incidents.append({
            "type": kind, "side": side, "minute": rng.randint(4, 87),
            "player": player.name, "label": label, "detail": detail,
        })
    incidents.sort(key=lambda event: event["minute"])
    return incidents


def play_match(rng, me: dict, opp: dict, xi: list[Player], opponent_squad: Squad | None = None,
               difficulty: str = "standard") -> dict:
    tuning = DIFFICULTIES.get(difficulty, DIFFICULTIES["standard"])
    swing = tuning["form_swing"]
    # Matchday form is intentionally noisy: a weaker XI can spring an upset.
    home_att = me["att"] + rng.uniform(-swing, swing)
    home_def = me["dfn"] + rng.uniform(-swing, swing)
    away_att = opp["att"] * (1 + tuning["attack_boost"]) + rng.uniform(-swing, swing)
    away_def = opp["dfn"] * (1 + tuning["defence_boost"]) + rng.uniform(-swing, swing)
    gf = poisson(rng, BASE_GOALS * math.exp((home_att - away_def) / 12))
    ga = poisson(rng, BASE_GOALS * math.exp((away_att - home_def) / 12))

    events: list[dict] = []
    opponent_players = list(opponent_squad.players) if opponent_squad else []
    for side, count, players, fallback in (
        ("home", gf, xi, "Your XI"),
        ("away", ga, opponent_players, "Opponent"),
    ):
        for _ in range(count):
            scorer = _scorer(rng, players, fallback)
            assist = _assist(rng, players, scorer.get("player_id"))
            event = {
                "type": "goal", "side": side, "player": scorer["player"],
                "player_id": scorer.get("player_id"), "pos": scorer["pos"],
                "minute": rng.randint(1, 90),
                "assist": assist["name"] if assist else None,
                "assist_id": assist["id"] if assist else None,
            }
            events.append(event)
    events.sort(key=lambda event: (event["minute"], 0 if event["side"] == "home" else 1))
    user_scorers = sorted(
        [{"player": e["player"], "player_id": e.get("player_id"), "minute": e["minute"], "pos": e["pos"]}
         for e in events if e["side"] == "home"],
        key=lambda item: item["minute"],
    )
    effective_me = {"att": home_att, "dfn": home_def}
    effective_opp = {"att": away_att, "dfn": away_def}
    match_stats = _match_stats(rng, gf, ga, effective_me, effective_opp)
    motm = _man_of_match(rng, events, xi, opponent_players)
    return {
        "gf": gf, "ga": ga, "scorers": user_scorers, "events": events,
        "broadcast_events": _broadcast_incidents(rng, xi, opponent_players),
        "stats": match_stats, "man_of_match": motm,
    }


def _at_half_time_score(match: dict) -> tuple[int, int]:
    home = sum(1 for e in match["events"] if e["side"] == "home" and e["minute"] <= 45)
    away = sum(1 for e in match["events"] if e["side"] == "away" and e["minute"] <= 45)
    return home, away


def _build_player_stats(matches: list[dict], xi: list[Player]) -> list[dict]:
    stats = {
        p.id: {"id": p.id, "name": p.name, "pos": p.pos, "rating": p.rating,
               "appearances": len(matches), "goals": 0, "assists": 0, "man_of_match": 0}
        for p in xi
    }
    for match in matches:
        for event in match["events"]:
            if event["side"] != "home":
                continue
            if event.get("player_id") in stats:
                stats[event["player_id"]]["goals"] += 1
            if event.get("assist_id") in stats:
                stats[event["assist_id"]]["assists"] += 1
        motm = match.get("man_of_match") or {}
        if motm.get("side") == "home" and motm.get("player_id") in stats:
            stats[motm["player_id"]]["man_of_match"] += 1
    return sorted(stats.values(), key=lambda p: (p["goals"], p["assists"], p["man_of_match"], p["rating"]), reverse=True)


def _achievements(matches: list[dict], result: str, perfect: bool, stats: dict, player_stats: list[dict],
                  budget: int | None, draft_cost: int, mode: str = "free", difficulty: str = "standard") -> list[dict]:
    wins = stats["wins"]
    shutout_streak = longest = 0
    for match in matches:
        if match["ga"] == 0:
            shutout_streak += 1
            longest = max(longest, shutout_streak)
        else:
            shutout_streak = 0
    single_match_goals: Counter[str] = Counter()
    comeback = False
    for match in matches:
        for event in match["events"]:
            if event["side"] == "home":
                single_match_goals[event.get("player_id") or event["player"]] += 1
        half_home, half_away = _at_half_time_score(match)
        if half_away > half_home and match["gf"] > match["ga"]:
            comeback = True
    top_goals = max((p["goals"] for p in player_stats), default=0)
    top_assists = max((p["assists"] for p in player_stats), default=0)
    earned = []
    catalog = [
        ("first_victory", wins >= 1, "FIRST VICTORY", "Record your first win", "⚡", 40),
        ("clean_sheet", any(m["ga"] == 0 and m["gf"] > m["ga"] for m in matches), "CLEAN SHEET", "Win a match without conceding", "🧤", 60),
        ("shutout_wall", longest >= 3, "THE WALL", "Keep three consecutive clean sheets", "🧱", 100),
        ("hat_trick", max(single_match_goals.values(), default=0) >= 3, "HAT-TRICK HERO", "Score three goals in one match with one player", "🎩", 120),
        ("golden_boot", top_goals >= 2, "GOLDEN BOOT", "Finish the campaign with a player scoring at least twice", "🥇", 100),
        ("playmaker", top_assists >= 3, "THE PLAYMAKER", "Record three assists with one player", "🎯", 100),
        ("comeback", comeback, "NEVER SAY DIE", "Win after trailing at half-time", "🔥", 90),
        ("goal_machine", stats["goals_for"] >= 20, "GOAL MACHINE", "Score 20 goals in one campaign", "🚀", 120),
        ("budget_master", result == "Champions" and budget is not None and budget <= 600 and draft_cost <= budget,
         "BUDGET MASTER", "Win the title with a €600m budget or less", "💎", 180),
        ("champion", result == "Champions", "CHAMPIONS", "Win the tournament", "🏆", 250),
        ("perfect_fifteen", perfect, "15 FOR 15", "Win every match and concede no goals", "🌟", 500),
        ("blind_scout", result == "Champions" and mode == "almanac", "BLIND SCOUT", "Win the campaign without seeing player ratings", "🕶️", 220),
        ("daily_winner", result == "Champions" and mode == "daily", "DAILY WINNER", "Win the shared daily challenge", "📅", 160),
        ("legend_slayer", result == "Champions" and difficulty == "legendary", "LEGEND SLAYER", "Win the campaign on Legendary difficulty", "👑", 300),
    ]
    for key, condition, name, description, icon, xp in catalog:
        if condition:
            earned.append({"id": key, "name": name, "description": description, "icon": icon, "xp": xp})
    return earned


def _penalty_shootout(rng: random.Random, home_xi: list[Player], away_xi: list[Player], me: dict, opp: dict) -> dict:
    """Resolve a drawn knockout tie with five kicks each, then sudden death."""
    home_score = away_score = 0
    kicks: list[dict] = []
    home_take = sorted((p for p in home_xi if p.pos in {"FWD", "MID"}), key=lambda p: p.rating, reverse=True) or home_xi
    away_take = sorted((p for p in away_xi if p.pos in {"FWD", "MID"}), key=lambda p: p.rating, reverse=True) or away_xi
    home_keeper = next((p for p in home_xi if p.pos == "GK"), None)
    away_keeper = next((p for p in away_xi if p.pos == "GK"), None)
    home_ability = max(0.66, min(0.88, 0.75 + (sum(p.rating for p in home_take[:5]) / max(1, len(home_take[:5])) - 75) * 0.006))
    away_ability = max(0.64, min(0.88, 0.75 + (sum(p.rating for p in away_take[:5]) / max(1, len(away_take[:5])) - 75) * 0.006))
    home_keeper_edge = ((home_keeper.rating if home_keeper else 70) - 75) * 0.002
    away_keeper_edge = ((away_keeper.rating if away_keeper else 70) - 75) * 0.002

    def take(side: str, round_no: int, kick_no: int):
        nonlocal home_score, away_score
        players = home_take if side == "home" else away_take
        player = players[(kick_no - 1) % len(players)]
        keeper_edge = away_keeper_edge if side == "home" else home_keeper_edge
        ability = (home_ability if side == "home" else away_ability) - keeper_edge
        scored = rng.random() < max(0.58, min(0.91, ability))
        if side == "home" and scored:
            home_score += 1
        elif side == "away" and scored:
            away_score += 1
        kicks.append({
            "side": side, "round": round_no, "kick": kick_no,
            "player": player.name, "scored": scored,
            "keeper": (away_keeper.name if side == "home" and away_keeper else home_keeper.name if side == "away" and home_keeper else "Goalkeeper"),
        })

    # Regulation shootout: five kicks per side, with early mathematical elimination.
    for kick_no in range(1, 6):
        take("home", 1, kick_no)
        take("away", 1, kick_no)
        remaining = 5 - kick_no
        if home_score > away_score + remaining or away_score > home_score + remaining:
            break

    # Sudden death is played in pairs until the teams differ after both have kicked.
    round_no, kick_no = 2, 6
    while home_score == away_score and round_no <= 30:
        take("home", round_no, kick_no)
        take("away", round_no, kick_no)
        round_no += 1
        kick_no += 1

    # A final safeguard keeps a corrupted or pathological RNG from hanging the campaign.
    if home_score == away_score:
        home_score += 1
        kicks.append({"side": "home", "round": round_no, "kick": kick_no, "player": home_take[(kick_no - 1) % len(home_take)].name,
                      "scored": True, "keeper": away_keeper.name if away_keeper else "Goalkeeper"})

    return {"home_score": home_score, "away_score": away_score, "winner": "home" if home_score > away_score else "away", "kicks": kicks}


def _shape_bonus(xi: list[Player], slot_positions: list[dict] | None) -> float:
    """Small tactical reward for a coherent user-adjusted shape."""
    if not slot_positions or len(slot_positions) != len(xi):
        return 0.0
    grouped: dict[str, list[dict]] = defaultdict(list)
    for player, point in zip(xi, slot_positions):
        grouped[player.pos].append(point)
    means = {pos: _avg([float(p["y"]) for p in points], 50) for pos, points in grouped.items() if points}
    if not all(pos in means for pos in ("FWD", "MID", "DEF", "GK")):
        return 0.0
    line_penalty = abs((means["MID"] - means["FWD"]) - 25) / 18 + abs((means["DEF"] - means["MID"]) - 23) / 18
    order_penalty = max(0.0, means["FWD"] - means["MID"] + 3) / 12 + max(0.0, means["MID"] - means["DEF"] + 3) / 12
    width_penalty = 0.0
    for pos in ("DEF", "MID", "FWD"):
        points = grouped[pos]
        if len(points) > 1:
            spread = max(float(p["x"]) for p in points) - min(float(p["x"]) for p in points)
            target = min(76, 24 + (len(points) - 1) * 13)
            width_penalty += abs(spread - target) / 55
    return round(max(-2.0, min(2.0, 1.8 - line_penalty - order_penalty - width_penalty)), 2)



def _campaign_league_table(rng: random.Random, squads: list[Squad], league_matches: list[dict], user_team_name: str = "Your XI") -> list[dict]:
    """Create a clearly labelled simulated 8-game comparison table for this campaign.

    The drafted XI uses its actual eight simulated fixtures. Other clubs receive
    an eight-match projection weighted by squad power; this is not an official
    UEFA standings feed.
    """
    rows: dict[str, dict] = {}
    powers = [float(s.power_index or s.starting_xi_rating or s.squad_rating or 65) for s in squads]
    average_power = _avg(powers, 70)
    for squad in squads:
        power = float(squad.power_index or squad.starting_xi_rating or squad.squad_rating or 65)
        points = gf = ga = wins = draws = losses = 0
        for _ in range(8):
            # A lightweight 8-fixture projection keeps the table responsive.
            strength = (power - average_power) / 13
            expected = max(0.25, min(0.82, 0.5 + strength * 0.12 + rng.uniform(-0.12, 0.12)))
            result_roll = rng.random()
            scored = max(0, int(rng.gauss(1.25 + strength * 0.18, 1.0)))
            conceded = max(0, int(rng.gauss(1.25 - strength * 0.12, 1.0)))
            if result_roll < expected:
                scored = max(scored, conceded + 1); wins += 1; points += 3
            elif result_roll < expected + 0.24:
                scored = conceded; draws += 1; points += 1
            else:
                conceded = max(conceded, scored + 1); losses += 1
            gf += scored; ga += conceded
        rows[squad.team] = {
            "team": squad.team, "played": 8, "wins": wins, "draws": draws, "losses": losses,
            "gf": gf, "ga": ga, "gd": gf-ga, "points": points, "is_user": False,
            "power_index": round(power, 1),
        }
    user = {"team": user_team_name, "played": len(league_matches), "wins": 0, "draws": 0, "losses": 0,
            "gf": 0, "ga": 0, "gd": 0, "points": 0, "is_user": True, "power_index": None}
    for match in league_matches:
        user["gf"] += match["gf"]; user["ga"] += match["ga"]
        if match["gf"] > match["ga"]: user["wins"] += 1; user["points"] += 3
        elif match["gf"] == match["ga"]: user["draws"] += 1; user["points"] += 1
        else: user["losses"] += 1
    user["gd"] = user["gf"] - user["ga"]
    rows["__user__"] = user
    ordered = sorted(rows.values(), key=lambda r: (r["points"], r["gd"], r["gf"], r["team"].casefold()), reverse=True)
    for index, row in enumerate(ordered, 1): row["rank"] = index
    return ordered


def _knockout_bracket(matches: list[dict], user_team_name: str = "Your XI") -> list[dict]:
    stages = ("Knockout play-off", "Round of 16", "Quarter-final", "Semi-final", "Final")
    bracket = []
    for stage in stages:
        indexed = [(i, m) for i, m in enumerate(matches) if m.get("stage") == stage]
        if not indexed: continue
        goals_for = sum(m["gf"] for _, m in indexed)
        goals_against = sum(m["ga"] for _, m in indexed)
        shootout = next((m.get("shootout") for _, m in reversed(indexed) if m.get("shootout")), None)
        if goals_for > goals_against: winner = user_team_name
        elif goals_for < goals_against: winner = indexed[-1][1].get("opponent_info", {}).get("name", "Opposition")
        elif shootout: winner = user_team_name if shootout.get("winner") == "home" else indexed[-1][1].get("opponent_info", {}).get("name", "Opposition")
        else: winner = "Level"
        user_advanced = goals_for > goals_against or (goals_for == goals_against and bool(shootout) and shootout.get("winner") == "home")
        bracket.append({
            "stage": stage, "opponent": indexed[0][1].get("opponent_info", {}).get("name", "Opposition"),
            "legs": [{"leg": m.get("leg") or 1, "gf": m["gf"], "ga": m["ga"]} for _, m in indexed],
            "aggregate_for": goals_for, "aggregate_against": goals_against,
            "shootout": shootout, "winner": winner, "user_advanced": user_advanced,
            "last_match_index": indexed[-1][0],
        })
    return bracket

def simulate_tournament(rng, xi: list[Player], style: str, squads: list[Squad], formation: str = "4-3-3",
                        budget: int | None = None, draft_cost: int = 0, difficulty: str = "standard",
                        mode: str = "free", tactics: dict | None = None,
                        slot_positions: list[dict] | None = None, team_name: str = "Your XI") -> dict:
    me = line_strength(xi, style, tactics)
    shape_bonus = _shape_bonus(xi, slot_positions)
    me["att"] = round(me["att"] + shape_bonus * 0.45, 1)
    me["dfn"] = round(me["dfn"] + shape_bonus * 0.55, 1)
    me["shape_bonus"] = shape_bonus
    user_xi = [{"id": p.id, "name": p.name, "pos": p.pos, "rating": p.rating,
                "origin_team": getattr(p, "origin_team", None)} for p in xi]
    pool = sorted(squads, key=lambda s: sum(squad_strength(s).values()))
    n = len(pool)

    def draw(k, lo=0.0, hi=1.0):
        band = pool[int(n * lo): max(int(n * hi), int(n * lo) + 1)]
        return rng.sample(band, min(k, len(band)))

    matches = []

    def record(stage, opponent_squad, leg=None):
        opponent_strength = squad_strength(opponent_squad)
        match = play_match(rng, me, opponent_strength, xi, opponent_squad, difficulty=difficulty)
        match.update(
            match_number=len(matches) + 1,
            stage=stage,
            opponent=f"{opponent_squad.team} {opponent_squad.season}",
            leg=leg,
            opponent_info=_team_preview(opponent_squad, opponent_strength),
            user_info={"name": team_name, "formation": formation, "attack": me["att"], "defence": me["dfn"],
                       "chemistry": me.get("chemistry", 50), "chemistry_links": me.get("chemistry_links", 0),
                       "shape_bonus": me.get("shape_bonus", 0),
                       "players": user_xi},
        )
        matches.append(match)
        return match

    pts = 0
    for opponent in draw(8):
        match = record("League phase", opponent)
        pts += 3 if match["gf"] > match["ga"] else 1 if match["gf"] == match["ga"] else 0

    def finish(result):
        gf = sum(m["gf"] for m in matches)
        ga = sum(m["ga"] for m in matches)
        wins = sum(m["gf"] > m["ga"] for m in matches)
        draws = sum(m["gf"] == m["ga"] for m in matches)
        losses = len(matches) - wins - draws
        clean_sheets = sum(m["ga"] == 0 for m in matches)
        goal_diff = gf - ga
        shutout_streak = longest_shutout = 0
        for match in matches:
            if match["ga"] == 0:
                shutout_streak += 1
                longest_shutout = max(longest_shutout, shutout_streak)
            else:
                shutout_streak = 0
        possession_avg = round(_avg([m["stats"]["home"]["possession"] for m in matches], 50), 1)
        shots = sum(m["stats"]["home"]["shots"] for m in matches)
        shots_on_target = sum(m["stats"]["home"]["shots_on_target"] for m in matches)
        player_stats = _build_player_stats(matches, xi)
        perfect = result == "Champions" and len(matches) == PERFECT_MATCHES and ga == 0 \
            and all(m["gf"] > m["ga"] for m in matches)
        stats = {
            "matches_played": len(matches), "wins": wins, "draws": draws, "losses": losses,
            "goals_for": gf, "goals_against": ga, "goal_difference": goal_diff,
            "clean_sheets": clean_sheets, "points_league_phase": pts,
            "win_rate": round(wins / max(1, len(matches)) * 100, 1),
            "average_goals": round(gf / max(1, len(matches)), 2),
            "possession_average": possession_avg,
            "shots": shots, "shots_on_target": shots_on_target,
            "shot_accuracy": round(shots_on_target / max(1, shots) * 100, 1),
            "longest_clean_sheet_streak": longest_shutout,
            "draft_cost": draft_cost, "budget": budget,
            "squad_average_rating": round(_avg([p.rating for p in xi]), 1),
            "shootout_wins": sum(1 for m in matches if (m.get("shootout") or {}).get("winner") == "home"),
            "shootout_losses": sum(1 for m in matches if (m.get("shootout") or {}).get("winner") == "away"),
        }
        achievements = _achievements(matches, result, perfect, stats, player_stats, budget, draft_cost, mode, difficulty)
        top_scorers = [p for p in player_stats if p["goals"] > 0][:5]
        top_assists = sorted((p for p in player_stats if p["assists"] > 0), key=lambda p: (p["assists"], p["goals"]), reverse=True)[:5]
        league_matches = [m for m in matches if m.get("stage") == "League phase"]
        league_table = _campaign_league_table(rng, squads, league_matches, team_name)
        return {
            "result": result, "mode": mode, "difficulty": difficulty, "team_name": team_name, "points_league_phase": pts, "goals_for": gf,
            "goals_against": ga, "perfect": perfect, "matches": matches,
            "league_table": league_table, "league_table_note": "Simulated campaign table: your row uses your actual league-phase results; other clubs are eight-match projections based on squad strength.",
            "knockout_bracket": _knockout_bracket(matches, team_name),
            "stats": stats, "player_stats": player_stats,
            "top_scorers": top_scorers, "top_assists": top_assists,
            "achievements": achievements, "achievement_xp": sum(a["xp"] for a in achievements),
        }

    def tie(stage, opponent, two_legs=True):
        legs = [record(stage, opponent, 1), record(stage, opponent, 2)] if two_legs else [record(stage, opponent)]
        agg_f, agg_a = sum(m["gf"] for m in legs), sum(m["ga"] for m in legs)
        if agg_f == agg_a:
            opponent_xi = list(opponent.players)
            shootout = _penalty_shootout(rng, xi, opponent_xi, me, squad_strength(opponent))
            legs[-1]["shootout"] = shootout
            legs[-1]["aggregate"] = {"home": agg_f, "away": agg_a}
            return shootout["winner"] == "home"
        return agg_f > agg_a

    if pts < 8:
        return finish("Eliminated in league phase")
    if pts < 13 and not tie("Knockout play-off", draw(1, 0.2, 0.7)[0]):
        return finish("Eliminated in knockout play-off")
    for stage, lo in (("Round of 16", 0.3), ("Quarter-final", 0.5), ("Semi-final", 0.7)):
        if not tie(stage, draw(1, lo, 1.0)[0]):
            return finish(f"Eliminated in {stage}")
    if not tie("Final", draw(1, 0.8, 1.0)[0], two_legs=False):
        return finish("Lost the final")
    return finish("Champions")
