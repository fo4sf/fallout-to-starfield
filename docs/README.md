# Documentation index

Where to find things, current first. The front page is the [repository README](../README.md).

## Start here

| If you want to... | Read |
|---|---|
| understand what the project is, how it is done and which compilers it uses | [HOW-IT-WORKS.md](HOW-IT-WORKS.md) |
| see where the project stands | the [README status table](../README.md#where-it-stands) |
| see the plan and the order of work | [ROADMAP.md](ROADMAP.md) (start at the top) |
| see the dated history up to 10 Dec 2026 | [CHANGELOG.md](CHANGELOG.md) |
| read the owner's October playtest notes | [owner/playtest-issues.md](owner/playtest-issues.md) (the 19 Dec playtest is tracked privately; a public summary will follow) |
| set up the tools on your PC | [SETUP.md](SETUP.md) (pinned game and tool versions) |
| understand the method | [PLAN.md](PLAN.md) and [FORMAT-GAP.md](FORMAT-GAP.md) |
| review the repo with an AI assistant | [ai/for-ai-reviewers.md](ai/for-ai-reviewers.md) |
| report a problem from play | [community/reporting-tool.md](community/reporting-tool.md) |

## By area (the order of work)

| Area | Notes |
|---|---|
| Pip-Boy and UI | [ui/pipboy-arm-visibility-study.md](ui/pipboy-arm-visibility-study.md), [ui/pipboy-map-s1-s4.md](ui/pipboy-map-s1-s4.md), [ui/pipboy-c4-fixes.md](ui/pipboy-c4-fixes.md), [ui/fo4-menus-hosting.md](ui/fo4-menus-hosting.md), [ui/fo4-hud-options.md](ui/fo4-hud-options.md), [ui/starfield-map-menus.md](ui/starfield-map-menus.md) |
| Vault 111 and the new game | [newgame/vault111-start.md](newgame/vault111-start.md) |
| Power armor | [powerarmor/power-armor-core.md](powerarmor/power-armor-core.md) |
| Concord and the first mission | [mission/when-freedom-calls.md](mission/when-freedom-calls.md) |
| Weapons and combat | [combat/combat-core.md](combat/combat-core.md), [design/gunplay-study.md](design/gunplay-study.md) |
| Missions and quests | [testing/quest-test-plan.md](testing/quest-test-plan.md), [quests/known-bugs/README.md](quests/known-bugs/README.md), [research/all-games-quests-scripts.md](research/all-games-quests-scripts.md) |
| The map and the world | [terrain/map-markers.md](terrain/map-markers.md), [terrain/border.md](terrain/border.md), [terrain/](terrain/) |
| Other Fallout games | [core/port-requirements.md](core/port-requirements.md), [research/core-fit-by-title.md](research/core-fit-by-title.md), [quests/fo3-fnv-conversion-readiness.md](quests/fo3-fnv-conversion-readiness.md) |
| The living world (combined core) | [combined-core.md](combined-core.md), [combined-core-cpp-port.md](combined-core-cpp-port.md), [combined-core-gateways.md](combined-core-gateways.md), [spikes/combined-core-probes.md](spikes/combined-core-probes.md) |
| Our own planet | [planet/planet-probe.md](planet/planet-probe.md) |
| The launcher | [ai/launcher-backbone.md](ai/launcher-backbone.md), [ai/launcher-recovery.md](ai/launcher-recovery.md) |

## Reference

- [JOURNAL.md](JOURNAL.md): the dated evidence log, newest last, append-only.
- [measurements/](measurements/): measured format differences.
- [RISKS.md](RISKS.md) and [spikes/](spikes/): the early risks and the experiments that answered them.
- [CELL-EXPORT.md](CELL-EXPORT.md), [REFERENCE-LINKS.md](REFERENCE-LINKS.md), [RESUMING-BUILDS.md](RESUMING-BUILDS.md),
  [INTERIOR-ACCEPTANCE.md](INTERIOR-ACCEPTANCE.md): tool and format manuals.
- [research/](research/): research notes per system, from October to early November 2026. Reference, not status.
- [ai/](ai/): the agents' decisions, research log and briefs. Two agent briefs sit at this folder's root:
  [CHATGPT-BRIEF.md](CHATGPT-BRIEF.md) and the handoff of 3 Nov 2026, [CODEX-HANDOFF.md](CODEX-HANDOFF.md), whose
  file-ownership rules still apply.
- [media/](media/): in-game screenshots, a few offline renders of converted Fallout 4 meshes, and maps. They show
  Bethesda-owned visuals and are excluded from the project's license. Some JSON reports under
  [terrain/data/](terrain/data/) and [actors/data/](actors/data/) hold counts, cell lists and record names taken from
  Fallout4.esm; they carry no game assets.

## History

Kept as a record. Do not use these as a task list.

- Front-page status of earlier months: [the dated log to 10 Dec 2026](CHANGELOG.md),
  [3 November 2026](history/readme-status-2026-11-03.md), [October 2026](history/readme-progress-2026-10.md).
- November merge plans: [merge-plan-20261120.md](merge-plan-20261120.md),
  [merge-plan-x4-followup-20261121.md](merge-plan-x4-followup-20261121.md).
- The Round 9 issue ledger of 21 Nov: [known-issues.md](known-issues.md) (kept in place; tests read it).
- Old PC test cards: [history/](history/) and the candidate cards in [testing/](testing/).
- Early plans and briefs: [WORK-PACKAGES.md](WORK-PACKAGES.md), [ACTOR-MILESTONE.md](ACTOR-MILESTONE.md),
  [REVIEWS.md](REVIEWS.md) (early October 2026); [PLAY-AND-TEST.md](PLAY-AND-TEST.md) (withdrawn by the owner on
  19 Oct 2026); [slice/](slice/) and [handoff-archive/](handoff-archive/).
