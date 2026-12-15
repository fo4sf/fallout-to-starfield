# New-game script parity lines (D-RULE-13)

One line per behaviour copied from Fallout 4, or deliberately not copied. A line counts once a second reader has it.
Engine citations (module offsets, cache files) are kept in the private lane notes, not here.

## Vault 111 discovered at the exit (`ArrivalDiscoveryFix`, 12 Dec 2026)

| behaviour | Fallout 4 | ours | port or deviation | second reader |
|---|---|---|---|---|
| which reference is "Vault 111" on the map | one map marker in the Commonwealth (READ, earlier lift-sources report) | the core world's converted copy of that marker (`ExitAnchorId`); the Pip-Boy map reads this one. The new-game plugin's dedicated marker (`ArrivalDiscoveryId`) stays as a second reference | PORT for the core marker; the dedicated marker is a DEVIATION kept from the build before | holds: the review named the core marker as the Pip-Boy's row (READ) |
| when it is discovered | by the game itself, when the lift's load door puts the player inside the marker's radius (READ by one reader, not re-read by the second) | by script at the first confirmed arrival: shown, travel allowed and marked discovered, on both references (`ArrivalDiscoveryFix=1`); `0` = the build before (shown and travel only, never marked discovered) | DEVIATION: script flags instead of the game's own proximity discovery | Starfield side holds (READ: the two script calls set these states and nothing else); Fallout 4 side not re-read |
| discovery banner, sound and experience | shown and paid by the game at that moment (READ by one reader) | none from the game on this path. The game shows at most its small "map marker added" text. `ArrivalDiscoveryNotice` (off by default) can show our own stand-in text | DEVIATION, open: the Fallout 4 result needs the game's own discovery to run at the exit (a later build) | not run in game |
| a second banner later | none (one marker, discovered once) | none expected: neither reference is left shown-but-undiscovered, which is the state the game discovers later (READ of the game's proximity check: it skips a marker that is both shown and discovered, and a disabled one) | PORT of the outcome | Starfield check READ by two readers; no game row yet |
| fast travel after the exit | allowed once Vault 111 is discovered | the core marker allows travel after the fix (D-WORLD-07) | PORT of the outcome | not run in game |
| other locations at the exit | undiscovered until found | untouched by this change (D-WORLD-05) | PORT | by construction: the fix names two references only |

The rows above describe modes 1 and 2. They stay in the script as switch values.

## Vault 111 discovered by the game itself (`ArrivalDiscoveryFix=3`, default, D-WORLD-22, 12 Dec 2026)

| behaviour | Fallout 4 | ours | port or deviation | second reader |
|---|---|---|---|---|
| who discovers Vault 111 | the game, by its own proximity check (READ by one reader) | the game, by the same kind of check in Starfield. No script call marks the marker shown, travel-allowed or discovered in this mode | PORT | Starfield check READ by two readers (lane notes); this mode's use of it not yet read by a second reader |
| banner, sound and experience | the game's own, at the lift exit | the game's own, expected once the landing is confirmed (fade in and platform rise done) | PORT of the outcome | not run in game |
| how the marker comes to be checked | the marker is in the Commonwealth when the player arrives through the lift's load door | DEVIATION, forced: the core marker is not in the arrival world before the player is, and the game lists a world's markers only on entering an interior or another world. So, under the ride's black screen, the script puts the core marker at its own spot (record position plus the merge offset, the rule `FO4SF_MapMarkers` uses) and sends the player once to our own empty start room and back | DEVIATION (one hidden extra trip in the ride) | single reader; no game row yet |
| moving the core marker from this script | n/a | DEVIATION from the earlier rule that the new-game script never moves `ExitAnchorId`. Since the exit target became a separate reference the player is no longer moved to this marker, and `FO4SF_MapMarkers` moves the same reference to the same spot a few seconds after every landing. The player is still never moved to it | DEVIATION, needs the lead's sign-off | not reviewed |
| when the banner may fire | at the exit, on screen | location discovery is held off on our own input layer from before the marker enters the world until the landing is confirmed, so nothing is discovered under the black | DEVIATION (timing control) | not run in game |
| a second "Vault 111" | one marker | the dedicated marker is never enabled, shown or moved in this mode, and is switched off if an earlier build's ride enabled it: the game skips a disabled marker | PORT of the outcome | Starfield check READ by two readers; no game row yet |
| other locations at the exit | undiscovered until found | no other marker is put into the world by the trip, and the only one in range of the exit spot is Vault 111 (D-WORLD-05) | PORT | distances computed by one reader from the installed data |
| if the trip cannot run | n/a | nothing is marked; one log line gives the reason; the game may discover the marker later, as before these changes | DEVIATION, logged | offline tests only |

## Pip-Boy pickup, door console, lift arrival (pip-exit lane, 13 Dec 2026)

Fallout 4 side: the owner's reference run of 13 Dec 2026 with our logger. `n=` is a line of that run's raw trace
(private, not in Git). One reader per line unless said. Nothing below has run in our game.
No hold of ours reads a mission stage (D-WORLD-21); each has a safety timer (timer 11) and is dropped on a load.

Second reader, 13 Dec 2026 (offline only): re-read the trace lines n=1364 to n=1408 and n=1433 to n=1469 against the
three tables. The control sets, the 11.2 s console total, the 3.5 / 4.7 / 0.6 / 0.8 / 1.6 s console steps and the
8.9 s beat agree with the trace. Frame reads and the Fallout 4 script-source lines were not re-read, except that the
console's "Stage3" call is in Fallout 4's quest script. One defect found and fixed: a later ride up (our stage already
200) kept the ride's hold until timer 11; see the "later rides up" line. The "second reader" column below still says
"none yet" for every line that needs a game row.

### Pip-Boy pickup (`HandlePipboyPickup`)

| behaviour | Fallout 4 (evidence) | ours | port or deviation, known gap | second reader |
|---|---|---|---|---|
| controls from the press | move, camera switch and menu OFF 0.8 s after the press; look, fight, activate, jump, VATS, sneak stay on (n=1367) | the same three off, on our own input layer, at the press (`BeginSceneHold` kind 1) | PORT. Gap: ours locks 0.8 s earlier | none yet |
| weapon | put away 0.7 s after the press (n=1366) | `SheatheWeapon` at the press, first person forced | PORT | none yet |
| the hand animation | 14.7 s on a pickup furniture (n=1369 to n=1372) | Starfield's examine-watch idle once and a 2 s wait (`PipboyPickupHold`) | DEVIATION, stand-in S-45 until the animation is converted (D-PIP-14) | none yet |
| arm up and boot film | 8.5 s, played by the game (n=1373 to n=1376) | not built: the Pip-Boy plugin has no "open from a script" route. The script asks through the hook `RequestPipboyPlugin(2)`; with no route it logs `reason=no_plugin_route` and goes on | GAP, needs a plugin change (S-45) | none yet |
| first open | the game opens the Pip-Boy itself with the menu control still off (n=1376) | asked through the same hook; until the plugin answers it the Pip-Boy does not open by itself | GAP (same plugin change) | none yet |
| controls back | every control on 0.7 s after the player's first close (n=1383 to n=1387) | the hold ends at the first close that lasts 1 s (`PipboyCloseSettle`: the boot film closes and reopens the menu). With no plugin route the hold ends after the 2 s wait | PORT of the order; the 1 s settle is a DEVIATION | none yet |
| autosave | after the first close ("Autosaving..." with controls back) | `TriggerVaultPickupAutosave` only from `FinishPipboyPickup`, after the hold is dropped | PORT (the build before saved at the press) | none yet |
| refused in combat | yes (Fallout 4 script source, pickup object) | not copied: a stuck combat state would make the Pip-Boy impossible to take | DEVIATION, on purpose | none yet |
| a way out if something stalls | none seen in the trace (UNPROVEN whether Fallout 4 has one) | timer 11 after 150 s, timer 12 when the asked-for open does not come within 6 s, and every load | DEVIATION (safety) | offline tests |

### Pip-Boy key before the pickup (`sfse/FO4SFPipboyMenu/FO4SFPipboyMenu.ini`, `RequirePickup`)

| behaviour | Fallout 4 (evidence) | ours | port or deviation, known gap | second reader |
|---|---|---|---|---|
| Pip-Boy key before the pickup | dead from the first second to the first close after the pickup: every controls line from n=144 to n=1367 has the menu off, first on at n=1387 | `RequirePickup=1` in the repo ini (it was 0; the installed game has had 1 since 12 Dec). The plugin's own built-in default is still 0 and is not changed in this lane | PORT. Gap: between the pickup and the first close our key already works (the plugin does not read the game's menu-control switch) | none yet |
| Pip-Boy key during a scripted hold (fix1 integration) | dead for the whole scene: the scene's input layer has the menu control off | the plugin reads `FO4SF_PipboyKeyHold` (FO4SFCoreValues.esm 0x86A, bound by `PipboyKeyHoldId`) and gives its keys back 30 s after it first read 1. A hold still running after 24 s (`PipboyKeyHoldRefresh`) writes 0 for 0.4 s (`PipboyKeyHoldRefreshGap`) and 1 again (timers 16, 17), which starts the plugin's 30 s again | DEVIATION (stand-in): the key can open in each 0.4 s gap. Ends when the plugin's safety time becomes a setting | offline tests (`test_fix1_newgame`); no game row yet |

### Door console (`ActivateGearDoorConsole`)

Seconds are after the press. Fallout 4 drives this scene with animation events; ours uses timed waits only (known
bug OPEN-02: the door must never wait on the plug-in animation).

| behaviour | Fallout 4 (evidence) | ours | port or deviation, known gap | second reader |
|---|---|---|---|---|
| controls | move, camera switch, menu and VATS OFF at 0.9 s (n=1394); all on at 11.2 s (n=1408) | the same four off at the press (`BeginSceneHold` kind 2), on at 11.2 s | PORT. Gap: ours locks 0.9 s earlier | none yet |
| arm | the right hand pulls the plug from the Pip-Boy, 1.2 to 3.5 s (frame read) | Starfield's examine-watch idle once at the press | DEVIATION, stand-in S-46 (hand animations later, D-PIP-14) | none yet |
| cover flips | console animation "Stage2" at 3.5 s, with the screen (n=1398; Fallout 4 quest script) | console "Stage2" at 3.5 s (`ConsoleArmLead`) | PORT | none yet |
| screen | the Pip-Boy shows "VAULT DOOR REMOTE ACCESS" and "READY" for 4.7 s, "READY" dim first (n=1398 to n=1399) | two plain game messages, the second 1.0 s after the first, 4.7 s in all. On the glass once the plugin answers `RequestPipboyPlugin(3)` | DEVIATION, stand-in S-46: the plugin has no "show text on the glass" call | none yet |
| red button | pressed by the animation itself at 8.8 s, no second key press (n=1400; Fallout 4 quest script) | console "Stage3" at 8.8 s, no second press | PORT of the outcome. Whether our converted console has a "Stage3" clip is UNPROVEN (a refused clip changes nothing else) | none yet |
| door starts | 9.6 s (n=1402 to n=1403), from the console's "Stage4" event | 9.6 s, by `SetOpen` as before | PORT of the time; DEVIATION in the trigger (timer, OPEN-02) | none yet |
| alarm lights, strobe, exit lighting, music | switched on with the door (Fallout 4 quest script) | not built here | GAP | none yet |
| no Pip-Boy yet | fail sound, a short scene the first time (Fallout 4 script source; not in the run) | our message, no sound (unchanged) | GAP, low value | none yet |
| refused in combat or seated | yes (Fallout 4 script source) | not copied | DEVIATION, on purpose (same reason as the pickup) | none yet |
| a way out if something stalls | UNPROVEN | timer 11 after 25 s; a door that does not open still gives control back | DEVIATION (safety) | offline tests |

### Lift ride and arrival at the top (`PrepareForLiftPlatform`, `BeginLiftHold`, `BeginArrivalBeat`, `FinishArrivalBeat`)

The hidden trip of D-WORLD-22 is unchanged: it still runs under the held black, the game's location discovery is still
released after the fade in, and stage 200 still follows that release. Since fix1 (14 Dec 2026) the release comes at the
end of the 8.9 s beat on the first exit, whether or not our platform has finished rising (before: after the rise, which
made the lock 15.7 s in the owner's run of 13 Dec).

| behaviour | Fallout 4 (evidence) | ours | port or deviation, known gap | second reader |
|---|---|---|---|---|
| stepping on the platform | weapon away, first person, controls off before the box (n=1433 to n=1436; lift script) | first person and weapon away when the box is asked for; the controls go off when the ride is accepted, not at the box | PORT of weapon and camera. DEVIATION: our hold starts at "Continue", so a refused ride never leaves a hold behind | none yet |
| controls during the ride | move, fight, camera switch, menu, activate, VATS, jump, favourites OFF; look and sneak on (n=1436) | the same set off (`BeginSceneHold` kind 3; jump goes with movement in Starfield) | PORT | none yet |
| controls at the top | everything off, also look and sneak, from the load to the end of the clip (n=1458 to n=1469) | everything off from the black lifting to the end of the beat (`ArrivalBeatLockLook`); under the black the ride's set stays | PORT. Gap: look is locked later than in Fallout 4 (the black hides the difference) | none yet |
| the ride-up clip | 8.9 s in first person after the black lifts: shaft, hatch to white, hand shields the eyes (n=1461 to n=1462; frames) | no clip. The player stays locked in first person for 8.9 s (`ArrivalBeatSeconds`) while our platform rises. fix1 (14 Dec): the 8.9 s decide; with `ArrivalLandDuringRise` (default on) the landing and the controls come at the beat's end (timer 13) even when our platform clip (11.7 s) still runs under the floor box, and the player is not put back on the pad when it ends. Switch off = the hold lasts to the end of the rise, as before | DEVIATION, stand-ins S-47 and S-58. Fallout 4 also gives control before its platform clip ends (about a second; ours about 2 to 3 s) | fix1 second reader, offline tests; not run in game |
| the black lifting | one black with one loading screen inside it; the picture returns after the load | the fade in is asked only when no LoadingMenu is open and the last close is 0.3 s old (`CompleteLandingFadeIn`, timer 14; after 6 s it is asked anyway); the beat counts from that moment. Our black holds four place changes with five to six loading menus (D-WORLD-22) | DEVIATION in length and count (the hidden trip), PORT of "no picture under a loading screen" | fix1 second reader, offline tests; not run in game |
| objective "Exit Vault 111" | completed at the end of the clip (n=1463) | completed at stage 200, the end of the beat (it was stage 40, under the black) | PORT of the moment | none yet |
| "Go home" | shown in the same instant (n=1463 to n=1466) | the landing quests start at stage 200, as before | PORT | none yet |
| radio lines | three "signal found" lines as control returns (n=1466; frames); the stations appear on the RADIO page | two plain messages at stage 200 on the first exit; RADIO page untouched; the third line is not built (which quest gives it is UNPROVEN) | DEVIATION, stand-in S-48 | none yet |
| controls back | 0.5 s after the clip's end (n=1469) | right after the objective update and the radio lines, in the same script call | PORT of the order | offline tests |
| Vault 111 banner | none in this run (the marker starts discovered) | ours is kept (D-WORLD-22): the game's discovery is released just before the objective update, so the banner and the objective arrive together | DEVIATION, decided | Fix B's own tests still pass |
| image effects, music swell, bright exposure | two image effects and a music cue 8 s in (lift script) | not built | GAP | none yet |
| later rides up | UNPROVEN (the run has one ride) | held for the ride as the first; no beat and no radio lines; the hold ends at the first timer-1 pass after the black lifts and no ride state is left (`ReleaseLiftHoldAfterLaterRide`), since the landing check only runs on the first exit | DEVIATION (ours has a two-way lift) | second reader, offline test |
| a way out if something stalls | the lift script deletes its layer at the clip's end | a failed exit, a failed ride, every load, and timer 11 (120 s for the ride, re-armed to beat + 30 s at the top) | DEVIATION (safety) | offline tests |

### Loading menus under the lift's black and at exterior doors (fix2, loads lane, 14 Dec 2026)

Files: `Surface`, `SurfaceDirectBack`, `FinishSurface`, `EnterStartRoom`, `ContinueArrivalDiscoveryHop` in
`FO4SF_NewGameQuest.psc`; `FO4SF_PlacementLive.psc`; `scripts/doors/FO4SF_LoadDoorQuest.psc`. `FO4SF_Placement.psc`
is byte-frozen and unchanged. Dressing skipped: the loading screen's own art and the lift's image effects.

| behaviour | Fallout 4 (evidence) | ours | port or deviation, known gap | second reader |
|---|---|---|---|---|
| order at a load door | black first, the loading menu 0.35 s later (n=2258, n=2259) | the black is asked before the move (`BeginHeldTransferFade` inside the placement helper) | PORT of the order | offline tests |
| place changes per exterior door | one, straight to the spot (roof door, n=2261, n=2264) | two (move to the anchor, then SetPosition); ONE with `OneMove`, which is off until its game probe | DEVIATION while the switch is off. Gap: one loading menu more than Fallout 4 | offline tests; game probe owed |
| picture back at a door | after the load, never under it: about 1.8 s after the arrival (n=2264, n=2267) | when no LoadingMenu is open and the last close is 0.3 s old (`FadeMustWait`), then a 0.35 s fade in | PORT of the lock (never under the loading menu). DEVIATION: ours is driven by menu events, with a 6 s safety | offline tests |
| a door that fails | not seen in the run | the black is lifted on a failed exit and on a load in mid exit | DEVIATION (safety) | offline tests |
| place changes at the lift exit | one, inside one black of 11.65 s with one loading menu of 6.6 s (n=1446 to n=1461) | four calls on the player (13 Dec: six): exit target, start room, exit target, SetPosition. The start room trip is ours (D-WORLD-22, kept). THREE with `ArrivalDirectBack`, which is off until its game probe | DEVIATION, decided (the trip). Gap: three loading menus more than Fallout 4, two with the switch | offline tests; game rows owed |
| heading at the top | comes with the door's own arrival (n=1457) | carried from the start room's marker (`ArrivalHopCarriesHeading`); a turn only when it is off by more than 2 degrees | DEVIATION (two-step arrival) | offline tests |
| picture back at the top | 1.6 s after the loading menu closed (n=1459, n=1461) | fix1's hold, unchanged: no LoadingMenu open and the last close 0.3 s old | PORT of the lock | fix1's tests |

## The door console's cover and button move (fix3b, 15 Dec 2026)

DON'T REPEAT: Fallout 4's event names "Stage2"/"Stage3" on the Starfield console (no such events on its graph: two
Papyrus errors on 13 Dec); "Play02" (snaps the cover shut); the switch on without `FO4SFDoorConsole.esm` installed.

| behaviour | Fallout 4 (evidence) | ours | port or deviation, known gap | second reader |
|---|---|---|---|---|
| the cover flips as the console screen comes on | the console's Stage2 sequence | `PlayConsoleClip(portCon, "Play01")` at the same step of the timed sequence; the clip is Fallout 4's own cover motion, converted, on Starfield's generic state graph (`FO4SFDoorConsole.esm`) | PORT of the motion and its place in the order; the event name is Starfield's | offline tests (fail on 4210d578); the stage's `check_fix3b_console.py`; not run in game |
| the red button goes in | the console's Stage3 sequence | `PlayConsoleClip(portCon, "StateC_Play")`, same step as before | PORT, as above | as above |
| the switch | none | `ConsoleAnimGraph` is true; false again if the console plugin is not installed (script and plugin go in together) | ours (safety) | offline tests |
| pressing the console | the console itself | UNPROVEN: the proxy console is collision only in this build; the ported console is also watched | open | none; first row of the game run |
