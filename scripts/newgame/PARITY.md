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
