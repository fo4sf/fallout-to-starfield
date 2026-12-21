## In plain words

<!-- Two or three sentences a non-programmer can follow: what this changes. Link the issue. -->

## Why

<!-- The problem this solves or the goal it serves. Pull requests from forks must fill in "In plain words", "Why"
     and "AI assistance"; the pr-explained check fails if any of the three is empty. -->

## What changed

<!-- The files, and the effect a player or a developer will see. -->

## Evidence

<!-- Tick one and give the detail. Offline passes do not prove that something works in the game. -->

- [ ] Seen in game (build or commit, and where the evidence is)
- [ ] Offline tested (commands and results)
- [ ] Not tested yet (what remains to test)

## AI assistance

<!-- Which agent or tool wrote or suggested this, and what it was asked. "None" is a fine answer.
     Agents sign their name in the title. See docs/ai/for-ai-reviewers.md. -->

## Checks

- [ ] `python scripts/guard.py` prints `guard: ok`
- [ ] `python -m unittest discover -s tests -v` passes
- [ ] Synthetic tests added or updated where behaviour changed
- [ ] No game files, extracted assets, converted output, saves, secrets or machine-specific paths
- [ ] AI assistance and contribution roles are described accurately
- [ ] Format or legal claims link a source, or say they are unconfirmed
