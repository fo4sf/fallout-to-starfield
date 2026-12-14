# Map marker parity lines (D-RULE-13)

One line per behaviour copied from Fallout 4, or deliberately not copied. A line counts once a second reader has it.
Evidence ids: `n=` is a line of the owner's 13 Dec 2026 Fallout 4 reference trace, a frame is a file of that run's
capture; both are private and stay out of Git. Engine citations are in the private lane notes (Fix B, 12 Dec).

## Sanctuary Hills and Red Rocket discover on approach (trace-world lane, 13 Dec 2026)

DON'T REPEAT: (1) marking a place discovered by script: the game then never shows its banner for it; (2) expecting a
marker that `Place` moves into the world after the landing to be found by walking up to it: the game lists a world's
markers when the player enters an interior or another world (owner's walk of 13 Dec: Sanctuary, Red Rocket, Concord
and the museum stayed undiscovered); (3) waiting for the automatic reload: it is skipped when its return anchor is
not in the player's world, and it would come about 35 s after the landing. Fix B (the new game's arrival hop for
Vault 111) is not undone and not edited by any of this.

| behaviour | Fallout 4 | ours | port or deviation | second reader |
|---|---|---|---|---|
| Sanctuary's banner | the game's own "Discovered", once, when the player comes within the marker's radius: 3,537 units away no banner, 3,311 units away the banner is up (n=1507, n=1509; frames 182331_347 and 182332_092 of clip-182311) | the core marker's radius is 50 m (`DISCOVERY_RADIUS_M`, written by the terrain writer; `patch_marker_radius.py` sets it on a built plugin). The game's own check and banner; no script marks it | PORT | none; not run in game |
| Red Rocket's banner | the radius line is crossed between 2,042 and 1,588 units (n=1721, n=1725); the banner shows a few seconds later because an objective message holds the slot (frame 182643_765 of clip-182613) | radius 25.71 m, the game's own check and banner. The order of banner and objective messages is the game's | PORT | none; not run in game |
| how the two markers come to be checked | they are in the Commonwealth when the player arrives | DEVIATION, forced: our markers are not in the arrival world before the player is. The new game's ride calls `SuppressArrivalDarkHold` just before it moves the player to the surface; the first quest takes that as the signal, watches every 0.1 s for the player to stand outdoors, and puts the two markers at their spots at once (`PlaceArrivalSet`), so they are in the world when the ride's hidden trip to the start room makes the game list the world's markers. `PlaceArrivalSet` is also callable, for a ride that wants it done before its trip leaves | DEVIATION; it is a race against the trip's start (the trip waits for the player's body to load, the watch does not): UNPROVEN in game | none |
| Vault 111 at the lift | no banner in the reference run: the marker starts discovered (the first banner of the game is Sanctuary's) | our banner at the lift exit stays (D-WORLD-22, confirmed 13 Dec); its marker keeps the 30 m radius the exit's "only Vault 111 in range" arithmetic uses | DEVIATION, decided by the owner | Fix B lane |
| other places at the exit | undiscovered until found | from the exit spot Sanctuary's marker is 119 m away (radius 50 m) and Red Rocket's 315 m (radius 25.7 m): neither is in range (D-WORLD-05) | PORT | arithmetic in `tests/test_trace_world_markers.py` |
| every other marker (Concord, the museum, ...) | discovered on approach | unchanged: `Place` moves them in after the landing, so they are listed only after the next interior or load. Not in this change | DEVIATION, open | none |

## Concord, the museum, and the arrival (fix1, 14 Dec 2026, after the owner's run of 13 Dec, 18:03)

DON'T REPEAT: (4) Concord's marker stayed undiscovered with the player 2 m from it and the museum's at 2.4 m: `Place`
had moved both in at the landing, after the ride's hidden trip listed the world's markers; (5) about 300 markers were
moved in while the ride was landing; (6) `AddToMap` and `MoveTo` on the landing spot's pad, trigger and heading.

| behaviour | Fallout 4 | ours | port or deviation | second reader |
|---|---|---|---|---|
| places of the opening walk discover on approach | all are in the world when the player arrives | DEVIATION, forced, widened: after its two named markers the first quest has every quest put its map markers within `ArrivalNearRadius` (600 m) of the middle of the opening walk into the arrival world (`PlaceArrivalNearAll`, 16 of 313 in the 13 Dec build), before the hidden trip. Vault 111's marker is left to the new game (`ArrivalLeaveId`). Nothing is marked by script. It stops when the player has left | DEVIATION | none; not run in game |
| markers during the arrival | nothing to move | `Place` moves nothing while the new game quest's stage is from 30 (lift started) up to 200 (landed), at most `ArrivalDeferMax` (90 s) from its first outdoor pass (`ArrivalDefers`) | DEVIATION (ours alone) | none; not run in game |
| the landing spot's pad, trigger, heading | not Fallout 4's | never added to the map and the pad never moved (`IsMapMarkerEntry`, `LandingAt`) | ours | none |
| the border signal during a door's move | none | not read while a load door moves the player or the player's body is not loaded (`LoadDoorBusy`, FO4SF_LoadDoorQuest.IsBusy) | ours | none |
