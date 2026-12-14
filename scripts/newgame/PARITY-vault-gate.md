# The yellow Vault 111 gate: parity lines (D-RULE-13)

Kept apart from `PARITY.md` so two lanes do not write the same file end on the same day (trace-world lane, 13 Dec
2026). One line per behaviour copied from Fallout 4, or deliberately not copied. A line counts once a second reader
has it. Evidence ids: `n=` is a line of the owner's 13 Dec 2026 Fallout 4 reference trace, a frame is a file of that
run's capture; both are private and stay out of Git.

Which gate: the owner's snapshot of 13 Dec ("this is the gate i meant") and the reference frames show the two-leaf
yellow swing gate across the foot of the vault walkway. In Fallout 4's data that is the one movable object in the
cell (reference 0002FE24; ours FO4Port.esm 001317). The other candidate named for it (001A8009) is a door that
starts open in both games and is not on the way to the lift.

DON'T REPEAT: (1) leaves frozen on Fallout 4's own collision layer: the player walks through them (owner, 17 Oct);
(2) leaves frozen as plain static bodies: a solid rail he has to climb (owner, 13 Dec, "still"). Neither moved
anything. (3) "Place the leaves open": not what Fallout 4 does (the gate is shut before and after the war).

| behaviour | Fallout 4 | ours | port or deviation | second reader |
|---|---|---|---|---|
| the gate at rest | shut across the walkway, before and after the war (frame 182032_523 of clip-182030; pre-war clip-181120) | shut: two leaf objects at their hinges, meeting in the middle, each with its own two collision bodies (the one-piece model's own, moved to the hinge). The one-piece gate is switched off | PORT of the look; DEVIATION in the parts (two statics instead of one movable object) | none; not run in game |
| walking into it | it gives way; the player loses no speed (closed at 182032_523, behind him 0.35 s later at 182032_869; positions n=1418 to n=1420). No script, no lock, nothing that opens it: a hinge pushed by the body | a 0.1 s look opens both leaves 85 degrees about their hinges, away from the side the player stands on, in 4 steps of 0.04 s, once he is within 2.2 m of the gate's line (and within its width plus 1 m, on its floor) | STAND-IN (S-49): opened by distance, not pushed. Gap: it opens before he touches it. A look costs the interval plus about five frames of reads (near 0.2 s, about 1 m of a run) and the swing another quarter second, so a sprinting player can still touch a leaf while it turns: UNPROVEN either way | second reader 13 Dec (hinge positions now read once, which halved the reads per look); not run in game |
| collision | the leaves' own bodies move with them | each leaf is turned as a whole object, so its bodies are meant to turn with it (D-V111-07) | PORT of the intent; UNPROVEN that Starfield moves a static's bodies when a script turns it: the game row is to walk at a leaf from the side while it stands open | none |
| after passing | a leaf stays where the push left it: the owner's snapshot shows one leaf standing half open with nobody at it. Whether it ever swings back by itself is UNPROVEN | shut again 2 s after the player is 3.5 m from the line, or when he leaves the cell | DEVIATION, small | none |
| direction | away from the body, either way | away from the player, either way; the sign of the turn rests on the engine's heading rule (`ClockwiseAngles`): UNPROVEN, one value to flip | PORT of the outcome | arithmetic in `tests/test_trace_world_gate.py` |
| mission stages | none on the gate | none read (D-WORLD-21: works in every mode) | PORT | by construction |
