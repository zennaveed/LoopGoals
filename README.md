# LoopGoals — Final Edition (v1.0.2)

A single-player FastAPI football dice-draft game. Roll club squads, choose one player at a time for an open position, manage the transfer budget, and take your XI through a simulated European club campaign. The dice roll remains the core mechanic.

The interface uses an original light visual system with white surfaces, navy typography and blue accents. It does not use FIFA / EA Sports branding, team crests, tournament logos or licensed game artwork.

## First launch

**Windows:** double-click `start.bat`.

**macOS / Linux:**

```bash
chmod +x start.sh
./start.sh
```

Choose a custom club name in the campaign setup (up to 24 characters). The last name you used is remembered in the same browser on the same device and appears on the tactical board, line-ups, live scoreboard, standings, knockout brackets and campaign history.

The launcher installs dependencies, checks the local squad snapshot and attempts a refresh if the data is missing or older than 24 hours. It then starts the game at <http://127.0.0.1:8000/>. API documentation is available at <http://127.0.0.1:8000/docs>.

The first launch needs internet access to create the local data snapshot. After that, gameplay uses the local JSON file and does not call the football-data providers during a draft or match. If a later refresh fails, the last valid local snapshot is retained. To start with an existing snapshot without trying to refresh it, run `python run.py --no-refresh`.

## Game modes

### Classic draft

- Choose from 11 formations: 4-3-3, 4-4-2, 3-5-2, 4-2-3-1, 4-1-4-1, 3-4-3, 5-3-2, 5-4-1, 4-5-1, 3-6-1 and 4-3-2-1.
- Choose attacking, balanced or defensive mentality, low/balanced/high pressing and counter, balanced, possession or direct build-up.
- Choose a €500m, €600m, €700m or unlimited budget.
- Choose Rookie, Professional, World Class or Legendary difficulty.
- Roll a club squad, then sign players into matching open positions. Three rerolls are available for each draft.

### Daily challenge

A date-seeded challenge gives everyone using the same dataset the same roll sequence and fixed conditions: 4-3-3, balanced style, €600m and Professional difficulty. Results are stored in the browser's local Career Hub. This is a local record, not a shared online leaderboard.

### Almanac

A blind-scouting mode inspired by the reference game's rating-hidden draft. Player ratings, prices, squad power and remaining budget are withheld from the browser during drafting. Players are listed alphabetically within position groups, so the display does not reveal their rating order. The server still validates the budget and positions, and the campaign report reveals the squad's performance after the run.

## Difficulty and match randomness

Every fixture includes matchday form swings for both teams. Higher difficulties increase the opponent's attack and defensive strength and widen the range of form variation, so underdogs can still cause upsets while stronger opponents become more dangerous. Match outcomes use a Poisson goal model.

The live presentation reveals a pre-generated timeline through a browser clock. It includes goals, scorers, optional assists, chances, saves, corners, yellow cards and offsides, with score updates, goal overlays and distinct screen-shake effects for scoring and conceding. The Match Centre focuses on the live score, clock, key team metrics and event feed; no momentum graph is shown. Playback can be paused, resumed, sped up or skipped to full-time. It is a game simulation, not a live feed of real-world matches.

## Matchday flow

1. **Opponent preview:** inspect the opposing club, strength indicators and its generated starting XI alongside your drafted team.
2. **Live match:** follow the clock, score, event feed and match-centre statistics. Almanac hides ratings until the final report.
3. **Phase review:** after the eight-match league phase, review the campaign standings. After each completed knockout tie, review the bracket, aggregate score and penalty outcome before advancing.
4. **Full-time:** review team statistics, player contributions, Player of the Match and campaign awards.

Knockout ties that remain level on aggregate (including a drawn one-leg final) are decided by a simulated penalty shootout (five kicks each, then sudden death). League-phase draws remain draws, as in a league table. The kicks are animated in the event feed. The pre-match view lets you drag players to reposition them on the tactical board; **Reset shape** restores your selected formation. You can also start **Auto-play** to run through the remaining campaign automatically. The application uses a fixed light theme.

## League standings and knockout bracket

After the league phase, the game displays a sorted table with played, wins, draws, losses, goal difference and points. Your row is calculated from your actual eight simulated league fixtures. The other clubs are assigned eight-match projections weighted by squad strength so the single-player campaign has a full table; they are not official match results, live UEFA standings or a prediction feed. The screen labels this distinction.

After each completed knockout tie, a bracket card shows the round, opponent, each leg score, aggregate score, penalty shootout result when applicable, and whether your XI advanced or was eliminated. The final campaign report retains the full route. Auto-play also pauses briefly at phase recaps so the standings and bracket remain visible.

## Career Hub, statistics and achievements

The campaign report tracks wins, draws, losses, goals for and against, goal difference, clean sheets, penalty-shootout wins/losses, points, win rate, possession, shots, shot accuracy, draft spend and squad average rating. Player statistics include appearances, goals, assists and Player of the Match awards. Campaign awards include Golden Boot, Playmaker and MVP.

Achievements include First Victory, Clean Sheet, The Wall, Hat-trick Hero, Golden Boot, The Playmaker, Never Say Die, Goal Machine, Budget Master, Champions, 15 for 15, Blind Scout, Daily Winner and Legend Slayer. Achievements award XP.

The Career Hub stores campaign history, a local daily-challenge record, titles, goals, clean sheets, XP and unlocked badges in browser `localStorage`. Progress belongs to that browser/device and is not synced. Clearing browser storage erases it. Online accounts, cloud saves and global leaderboards are not included in this MVP.

## Player portraits

There are no generated or generic player faces. A real portrait lookup is attempted only when a player profile is opened. The lookup requires a high-confidence name match and, when available, a credible club match. If no suitable real image can be verified or loaded, the portrait area remains blank. Portrait requests are cached and rate-limited; they are not made during rolls, line-up rendering or match playback.

TheSportsDB artwork may be user-contributed. Public availability does not grant commercial image rights. Check provider terms and obtain any necessary permissions before a public or commercial release.

## Visual design, accessibility and performance

- Light theme with white cards, navy/black text, blue accents and a blue tactical board; no green pitch.
- Desktop uses a multi-panel layout. Tablet and mobile stack panels and keep long player lists independently scrollable.
- Match animations use CSS transforms and opacity transitions. Reduced-motion preferences disable nonessential motion and screen shake.
- Match events are generated once and revealed locally; the browser does not request a backend update for each match minute.
- Player portraits are looked up only on demand and cached. The rest of the game does not depend on image downloads.
- No third-party animation framework, video or audio bundle is needed for core gameplay.

## Data pipeline

The refresh script currently combines:

- **Registered clubs and squads:** UEFA's 2026/27 matchday squad-change tracker and linked club squad pages.
- **Player ratings:** EA's public FC 27 ratings endpoint. These are FC 27 base-card ratings, not live real-world performance ratings.
- **Squad power index:** a derived project index: 70% best available 4-3-3 starting-XI average plus 30% top-18 squad average. This is not an official competition table or UEFA ranking.
- **Draft values:** generated from the rating curve in `app/data.py`.

Manual refresh:

```bash
python scripts/refresh_data.py
```

The refresh script writes `data/squads.json` atomically and will not replace a valid snapshot with a failed or partial download. Players without a confident EA rating match receive a clearly labelled estimated baseline rating of 66. Check `estimated_players` in `/meta` after refreshing.

External source pages and endpoints can change, rate-limit requests or impose reuse restrictions. Scraping access does not itself grant permission to redistribute the source data. Review UEFA and EA terms before public or commercial release.

## API endpoints

- `GET /health` — app and dataset readiness.
- `GET /meta` — dataset season, update time, counts, modes and difficulty names.
- `GET /rankings` — clubs ranked by the derived squad power index.
- `GET /api/player-photo?name=...&team=...` — on-demand real portrait lookup; returns `photo_url: null` when there is no confident match.
- `POST /games` — create a draft.
- `POST /games/{id}/roll` — roll a club squad.
- `POST /games/{id}/pick` — sign a player into a valid open slot.
- `POST /games/{id}/positions` — save manually adjusted tactical-board positions.
- `POST /games/{id}/positions/reset` — restore the selected formation shape.
- `POST /games/{id}/simulate` — generate the campaign, opponent previews, match events, stats, player leaders and achievements.

## Project structure

```text
app/                    FastAPI routes, local data models and simulation engine
scripts/refresh_data.py Squad and rating snapshot refresh
data/                  Local squads.json is generated on first launch
static/index.html       Responsive game UI and client-side match presentation
tests/                  Automated tests and parser fixtures
run.py                  Refresh-aware launcher
start.bat               Windows launcher
start.sh                macOS / Linux launcher
```

## Version 1.0 additions

- Rebranded the game as **LoopGoals — Roll. Build. Conquer.**; the dice-based draft remains the central gameplay loop.
- Added the post-league standings table, with actual user results and clearly labelled strength-weighted projections for other clubs.
- Added phase-by-phase knockout brackets, aggregate scores, shootout results and progression/elimination markers.
- Added phase recaps to manual play and auto-play, including when a campaign ends in the league phase or an early knockout.
- Added the complete knockout route to the campaign report.
- Expanded the formation library to eleven formations and added tactical presets for pressing and build-up play.
- Added a Reset Shape action and a tactical-board reset API.
- Removed the match momentum graph to keep the Match Centre focused on the score, live clock, key team metrics and event feed.
- Added custom team names across draft, match presentation, tournament records and local campaign history. The latest name is remembered in the browser.
- Reworked match commentary so goal events use a stable time/content layout and remain readable on narrow screens.
- Reworked goal callouts into a compact scorer/team/score lower-third instead of oversized text across the stadium.
- Added penalty-wins and penalty-losses to the tournament report.
- Removed the dark-theme toggle; the light blue-and-white theme is now the single application theme.

## Development and tests

```bash
python -m pip install -r requirements.txt
python -m pytest -q
```

Tests use fixture data and mocked HTML fragments; they do not depend on external network access. The production `data/squads.json` snapshot is generated locally on first launch and is intentionally not shipped as fabricated player data.

## Current limitations

- This is a single-player MVP. Game sessions are stored in memory and are lost when the server restarts.
- Career and daily results are stored in browser storage only. Shared leaderboards, accounts, cloud saves and online multiplayer require a database, authentication, server-side result validation and anti-cheat safeguards.
- The current data pipeline targets the 2026/27 season. Its source configuration must be updated for a future season.
- The build environment used for this package could not perform a live refresh from UEFA and EA. The scraper is tested against local fixtures; the first data population must be run on a machine with internet access.


## Version 1.0 additions

- Added an end-of-league-phase standings screen. Your row uses the eight actual simulated fixtures from the campaign; the other clubs receive eight-match projections weighted by squad power. These projections are explicitly labelled and are not official UEFA standings.
- Added a knockout progress bracket after each completed tie, including two-leg aggregate scores, penalty shootout outcomes and progression/elimination status. The final campaign report includes the complete route.
- Added phase recaps to both manual progression and campaign auto-play. Auto-play pauses briefly on each phase recap before continuing.
- Rebranded the game as **LoopGoals** (Roll. Build. Conquer.). The dice-based draft remains the core mechanic.


## Version 1.0.1 maintenance update

- Removed the dark-theme switch and all dark-theme styling. LoopGoals now uses its light blue-and-white theme consistently.
- Fixed campaign auto-play advancing with a stale global match index. Each live match now carries its own fixture index, so the full-time handler advances to the next fixture exactly once.
- Added fixture sequence numbers to generated campaign matches.
- Added stop-auto-play control on phase review screens and guards against stale automatic-advance timers after the player takes control.
