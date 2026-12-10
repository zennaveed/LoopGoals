# Changelog

## 1.0.2 — Club identity and final UX pass

- Added a custom team name across the full campaign experience.
- Remembered the last team name on the same browser/device.
- Removed the match momentum graph from the Match Centre and match data payload.
- Added finishing touches to form guidance, validation, keyboard focus and mobile career history.

## 0.9.0 — Tactical and matchday update

- Added 11 selectable formations, pressing and build-up tactics, draggable player positions and Reset Shape.
- Added knockout penalty shootouts after drawn aggregate ties, with animated kick-by-kick presentation and skip control. League-phase draws remain draws.
- Added campaign auto-play with a stop control.
- Added a two-team momentum graph showing both teams across the match.
- Rebuilt the commentary goal row to prevent narrow-column word wrapping.
- Replaced oversized goal/conceded text with a scorer, team, minute and score callout.
- Increased contrast and spacing in the pre-match starting line-ups.
- Added penalty shootout totals to campaign statistics.


## 1.0.0 — LoopGoals final edition

- Rebranded the app to **LoopGoals — Roll. Build. Conquer.** while keeping the dice-based draft as the core loop.
- Added a post-league-phase standings view with the user's actual eight match results and clearly labelled eight-match projections for the other clubs.
- Added a knockout progress bracket with leg scores, aggregate totals, penalty shootout outcomes and advancement/elimination states.
- Added phase recap screens to manual progression and campaign auto-play, including the league table when a campaign ends in the league phase.
- Added a complete knockout route to the final campaign report.
- Expanded the automated suite to 19 tests covering table integrity and bracket aggregation.


## 1.0.1 — Light-only and autoplay reliability

- Removed the dark-theme toggle, dark-mode styles and saved theme preference.
- Fixed the stale match index used by auto-play full-time callbacks, which could replay the same fixture.
- Added fixture numbers and per-match active indices to make campaign progression explicit.
- Added a stop control during automatic phase recaps and invalidated stale auto-advance timers when the user stops or takes control.
