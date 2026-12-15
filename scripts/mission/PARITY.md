# Mission script parity lines (D-RULE-13)

One line per behaviour copied from Fallout 4, or deliberately not copied. A line counts once a second reader has it.
Evidence ids: `n=` is a line of the owner's 13 Dec 2026 Fallout 4 reference trace, a frame is a file of that run's
capture; both are private and stay out of Git. "Not run in game" means exactly that: offline tests are not the game.

## Codsworth in Sanctuary (`FO4SF_Codsworth01Quest.psc`, trace-world lane, 13 Dec 2026)

DON'T REPEAT: (a) the talk waiting for an E press on an invisible talk object (the build before); (b) the keeper's
navmesh snap as the cure for "Codsworth falls through" (it logs `ground_dz=0.0`: he already stands at that height).

| behaviour | Fallout 4 | ours | port or deviation | second reader |
|---|---|---|---|---|
| "Talk to Codsworth" appears on the way up the street | the story sets it with the player about 16.6 m from Codsworth's spot; "Go home" is ticked (n=1519, n=1520, n=1523) | inside `TalkObjectiveRadius` (16.6 m) of Codsworth himself, once: objective 10 ticked, objective 20 shown. Only when the plugin carries objective 20 (`TalkObjective`, written by `dotnet/Mission` for a full-mission build); a plugin built before keeps "Go home" until the talk | PORT; gap: measured to his body, not to a fixed trigger | none; not run in game |
| who starts the first talk | Codsworth greets when the player is about 5 m away (n=1526; dialogue menu 2.6 s later, n=1529) | inside `GreetRadius` (5 m), once, the script makes the same activation the player's E press makes (the talk object when it stands, else Codsworth), so the same Starfield conversation opens. Never after the player talked first, in a fight, or with movement controls off | PORT of the outcome; the conversation itself stays Starfield's (owner direction) | none; not run in game |
| controls during the talk | fight and Pip-Boy off from the greeting, movement off from the first answer, all back 0.45 s after the menu closes (n=1531, n=1533, n=1547) | whatever Starfield's dialogue menu locks; no lock of ours | DEVIATION, open | none |
| "Talk to Codsworth" ticked | at the end of the talk, with the search objective (n=1543 to n=1549) | when the talk has handed over to the house search (stage 30 on) or the quest is complete (`SyncTalkObjective`, on the lane's own 1 s tick, so up to 1 s late); taken off the list if Concord was reached first | PORT | none |
| "Investigate Concord" | only at the end of the second talk, after both houses (n=1651 to n=1657) | objective 55 is shown in one place only, `CompleteS3AndPointToConcord`, which needs both houses cleared; the Concord mission is handed over only there or at stage 100 of the short talk | PORT; the Concord mission's own early listing (review of 13 Dec) is in `FO4SF_Min00Quest.psc`, not here | none |
| the house search | two houses, three insects each, either order (n=1571 to n=1657) | built already; off by default in the script, switched on by the installed plugin (`EnableS3HouseSearch` true in the installed FO4SFMission.esm, read 13 Dec) | PORT, as before | not run in game since |
| Codsworth stays on the ground | he hovers in the front yard (frames 182338_434 to 182348_880 of clip-182311); his placed height is a few centimetres under the land and the robot body's own hover offset carries him | DEVIATION, forced: our body does not hover by itself (D-ROBO-08). His body arrives 4 mm above our converted land (less than one height step of the terrain file) and the land within half a metre is higher than that, so he starts in the surface. `GuardCodsworthGround` sets him `GroundLift` (0.5 m) above his written height when his body first loads, and puts him back after a drop of `FallDrop` (2 m), with a log line each time | STAND-IN for the hover (the real cure is the body) | none; cause LIKELY, not proven: the `ground sample` log lines are the measurement |

## Codsworth after the owner's run of 13 Dec 2026, 18:03 (fix1, 14 Dec 2026)

DON'T REPEAT: (c) counting a house as searched when Codsworth alone stands at it, and starting the second talk whatever
the distance (it opened with the player on the museum roof, 425 m away, for 26 s); (d) setting the player's position
for a small step back at a talk (a loading screen); (e) looking for the 5 m greeting once a second (the tick ran
1.67 s apart: the greeting came at 1.85 m, 0.03 s after the player's own E press, as a second request).

| behaviour | Fallout 4 | ours | port or deviation | second reader |
|---|---|---|---|---|
| a house counts as searched | the player kills its three insects there (n=1571 to n=1638) | with the creature slot empty (the installed build): Codsworth stands at the house AND the player is within `S3WitnessRadius` (20 m) of him, outdoors, with Codsworth loaded (`IsPlayerWithCodsworth`). One log line when he waits for the player | DEVIATION, forced (no insects yet, S-23); the player's presence is the port | none; not run in game |
| the second talk | stage 40 makes Codsworth greet the player at the last house; menu 1.5 s later (n=1639) | starts only with the player within `S3TalkRadius` (6 m) of Codsworth (`StartS3Stage50Scene`), tried again every second and at the player's E press; a restart of it is dropped when the player is farther than `TalkLeaveRadius` (15 m) | PORT of the trigger; Codsworth does not walk up to the player (he stands at the house) | none; not run in game |
| Concord reached during the search, or before the first talk (then closed at stage 30, before the search starts) | the Sanctuary steps close there and Codsworth's "go to Concord" talk is skipped (the story quest's "reached Concord" stage; n=1890) | `CloseSearchForConcordFirst`: the search objectives leave the list, the quest goes to stage 100 and completes, no talk, no objective messages | PORT | none; not run in game |
| the greeting's distance | between 5.0 m and 3.6 m (n=1525 to n=1527) | inside `NearTickRadius` (30 m), until a talk was seen, one distance read every `NearTickSeconds` (0.25 s); the full rule runs once that read is inside 5 m. At a sprint (7 m/s) the greeting falls between 5.0 m and 3.25 m; the script's own reads take frames on top (measured in game by the `near_ticks` and `near_s` of the greeting line) | PORT of the distance, by polling | none; not run in game |
| the player presses E first | one talk | one activation in flight at a time (`talkActivateBusy`, dropped by a 5 s safety timer); the greeting is skipped, with a log line, when an activation is in flight or a talk was seen | PORT | none |
| the player's place at the talk | not moved | not moved; only a player standing inside Codsworth's chassis (under `CameraGuardInside`, 0.75 m) is still set back, with a `player_move` log line first | PORT; the chassis case is ours | none |

## Codsworth's body parts (fix3b, 15 Dec 2026, after the owner's run of 14 Dec)

DON'T REPEAT: copying the Mini Bot's body part data for the Mr. Handy body with its part types kept: the chest became
the head part and six parts shared one arm type.

| behaviour | Fallout 4 | ours | port or deviation | second reader |
|---|---|---|---|---|
| which part is the head, the eye, the torso, each arm | Fallout 4's own Mr. Handy body part data, one type per part | each part of `FO4SF_CodsworthBodyPartData` takes its type from that record, read from the player's Fallout4.esm at build time (`make_mission.py --codsworth-bptd 1`, `dotnet/Mission --codsworth-bptd`); no value is kept in this repository. The centre-of-mass part is ours and keeps its own type | PORT | `scripts/mission/check_codsworth_bptd.py` (fails on the 14 Dec builds), `tests/test_fix3b_codsworth_bptd.py`; not run in game |
| the talk camera on Codsworth | frames his eye stalk | UNPROVEN: no read shows that Starfield's talk camera uses the head part. Per-NPC zoom (D-DIALOGUE note) is not delivered by this | open | none |
