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
