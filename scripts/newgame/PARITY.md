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
