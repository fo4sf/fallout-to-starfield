<div align="center">

<img src="docs/media/fosf-banner.png" alt="FOSF banner: a green terminal-style hatch and the words FOSF, Fallout to Starfield" width="100%">

# FOSF: Fallout → Starfield

**Fallout, being rebuilt on Starfield's engine from the player's own copies of both games.**

[![Status: work in progress](https://img.shields.io/badge/status-work_in_progress-orange)](#where-it-stands)
[![Release: none yet](https://img.shields.io/badge/release-none_yet-lightgrey)](#install-and-testing)
[![CI](https://github.com/fo4sf/fallout-to-starfield/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/fo4sf/fallout-to-starfield/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/github/license/fo4sf/fallout-to-starfield)](LICENSE)
[![Last commit](https://img.shields.io/github/last-commit/fo4sf/fallout-to-starfield)](https://github.com/fo4sf/fallout-to-starfield/commits/main)
[![Starfield 1.16.244 + SFSE](https://img.shields.io/badge/Starfield-1.16.244_Steam_%2B_SFSE-1f6feb)](docs/SETUP.md)

[Where it stands](#where-it-stands) · [Screenshots](#screenshots) · [How it works](#how-it-works) ·
[The Starfield rebuild](#the-starfield-rebuild) · [Requirements](#requirements) · [Build](#build-from-source) · [Roadmap](#roadmap) ·
[Contributing](#contributing) · [Legal](#legal)

</div>

> [!WARNING]
> **Work in progress. There is nothing to download and play.** There is no release and no conversion pack. You
> build everything yourself, on your own PC, from your own copies of Fallout 4 (with all its DLC) and Starfield.
> **No game files are included.** This is an unofficial fan project, not affiliated with or endorsed by Bethesda
> Softworks, ZeniMax Media or Microsoft.

## What this is

Tools and plugins that carry the Fallout games into Starfield's engine (Creation Engine 2), starting with Fallout 4:

- **Converters** that read Fallout 4's plugins, archives, meshes, collision, terrain and navmesh and write
  Starfield plugins and archives.
- **SFSE plugins** for what scripts cannot reach, starting with Fallout 4's own Pip-Boy on the player's wrist.
- **Papyrus scripts** for the opening, the first missions, doors and power armor.
- **A launcher and test tools** that install each build with pinned hashes and a rollback.

Beside it runs the **Starfield rebuild**: Starfield's own program written again as C++ source, one function at a
time. Each function has to be proven to compile to the game's exact machine code, then reviewed and approved. See [The Starfield rebuild](#the-starfield-rebuild).

Neither game's executable is changed; only data from your own Fallout games is carried across. The aim: Fallout 4's
Commonwealth first, then Fallout 3, New Vegas, parts of Fallout 76, survival and Warfare. Today the work is on
Fallout 4's start: Vault 111, Sanctuary and, above all, Concord.

FOSF was called FO4SF until December 2026. Plugin, script and file names inside the project (`FO4SFPipboyMenu`,
`FO4SF*.esm`) keep the old name so existing test installs keep working.

## Where it stands

*Updated 31 Dec 2026, from the test build on the owner's PC.*

The current goal is one small area that plays well: Concord and the land around it, with raiders, loot, basic
survival and two groups living their own lives nearby. Fights, loot, food, healing and radiation now work in the
game; the living groups do not run in it yet, and nothing is ready for players. `main` holds the state of
21 Dec 2026: the game work since then is tested on the owner's PC and is not pushed yet.

**In game** = seen on the owner's test PC, bugs included; **offline** = code, data and tests only. The live state
of every part, updated through the day, is on [fallout.callscope.dev](https://fallout.callscope.dev). The Starfield
rebuild has [its own section](#the-starfield-rebuild).

| # | Area | State | Works | Main gaps | Notes |
|---|---|---|---|---|---|
| 1 | **Pip-Boy** | ![In game, with bugs](https://img.shields.io/badge/in_game-with_bugs-yellow) | On the wrist; Fallout 4's own pick-up and door-console animations play | Can crash on a page change; no mouse on the map | [ui](docs/ui/pipboy-c4-fixes.md) |
| 2 | **Vault 111 start and exit** | ![In game, with bugs](https://img.shields.io/badge/in_game-with_bugs-yellow) | New game → Pip-Boy → vault door → lift → surface | Long black screen on the lift; rooms too dark; some items missing | [new game](docs/newgame/vault111-start.md) |
| 3 | **Terminals and locks** | ![Offline](https://img.shields.io/badge/offline-spec_only-lightgrey) | Hacking and lockpicking logic written and tested offline | No terminal screen or lock minigame in the game | [roadmap](docs/ROADMAP.md) |
| 4 | **Power armor** | ![In game, with bugs](https://img.shields.io/badge/in_game-with_bugs-yellow) | Getting in and out of the suit; firing guns in it | Fade instead of the climb-in; no power armor HUD | [power armor](docs/powerarmor/power-armor-core.md) |
| 5 | **Concord** | ![In game, with bugs](https://img.shields.io/badge/in_game-with_bugs-yellow) | Walk in, street and museum fights; raiders have Fallout guns and armor | No Deathclaw; long spikes stick out of some raiders | [mission](docs/mission/when-freedom-calls.md) |
| 6 | **Weapons** | ![In game, with bugs](https://img.shields.io/badge/in_game-with_bugs-yellow) | 10mm kills raiders; laser musket and minigun fire | Iron sights sit high; Starfield's gun sounds and animations | [combat](docs/combat/combat-core.md) |
| 7 | **Loot** | ![In game, with bugs](https://img.shields.io/badge/in_game-with_bugs-yellow) | Raiders carry Fallout 4 loot and caps; some museum containers are filled | Many containers incomplete; menus still say "Credits" | [roadmap](docs/ROADMAP.md) |
| 8 | **Food, healing and radiation** | ![In game, with bugs](https://img.shields.io/badge/in_game-with_bugs-yellow) | Food, Stimpak and RadAway work; radiation lowers maximum health | No thirst, sleep or disease; food lying in the streets is unusable | [roadmap](docs/ROADMAP.md) |
| 9 | **Missions** | ![In game, with bugs](https://img.shields.io/badge/in_game-with_bugs-yellow) | Codsworth greets you; the Sanctuary and Concord missions run | Codsworth's path and closing talk are broken; insects missing | [quests](docs/testing/quest-test-plan.md) |
| 10 | **The world** | ![In game, with bugs](https://img.shields.io/badge/in_game-with_bugs-yellow) | Walk from the vault hill through Sanctuary to Concord | Still sits inside Starfield's Mars; the rest is untested in this build | [roadmap](docs/ROADMAP.md) |
| 11 | **Creatures** | ![Early](https://img.shields.io/badge/early-barely_started-555555) | Mole rats fought and died in one test; not kept in | Dead ones hang in the air; some wander off; Deathclaw does not attack | [roadmap](docs/ROADMAP.md) |
| 12 | **The living world** | ![Offline](https://img.shields.io/badge/offline-spec_only-lightgrey) | A small squad test is built and reviewed | Never run in the game | [roadmap](docs/ROADMAP.md) |
| 13 | **Fallout 3 and New Vegas** | ![Early](https://img.shields.io/badge/early-barely_started-555555) | Goodsprings and the Vault 101 exterior loaded in tests; not kept in | No people, water, trees or interiors | [roadmap](docs/ROADMAP.md) |
| 14 | **The wider game** | ![Early](https://img.shields.io/badge/early-barely_started-555555) | Skills and character sheet designed | Skills, jobs, settlements and Warfare are not playable | [roadmap](docs/ROADMAP.md) |

Dated history up to 10 Dec: [docs/CHANGELOG.md](docs/CHANGELOG.md). The owner's October playtest notes:
[docs/owner/playtest-issues.md](docs/owner/playtest-issues.md).

<details>
<summary><b>Earlier milestones (October and November 2026)</b></summary>

Seen in the test builds of that time. The table above is the present build.

| What | Seen |
|---|---|
| The Commonwealth exterior: the 64 × 64 cell core as Starfield terrain, 648,358 placed objects, walked from Red Rocket to the Diamond City gate | In game, 17 Oct |
| No invisible walls: Starfield's landing border is off in our world only ([border](docs/terrain/border.md)) | In game, 24 Oct |
| 16 interiors in game, including Vault 111, Vault 81, the Prydwen and Hotel Rexford; 253 more built | In game, October (16); offline (253) |
| A cut-down "When Freedom Calls" ran to completion ([mission](docs/mission/when-freedom-calls.md)) | In game, 19 Oct and 10 Nov |
| Our own new game ran from Vault 111 to the surface ([new game](docs/newgame/vault111-start.md)) | In game, 31 Oct |

More: [3 Nov](docs/history/readme-status-2026-11-03.md), [October](docs/history/readme-progress-2026-10.md).

</details>

## Screenshots

Taken in Starfield on the owner's test PC with converted data, bugs included. They show Bethesda-owned visuals and
are not covered by the project's license.

| | |
|:-:|:-:|
| <img src="docs/media/pipboy-wrist-stat-1216.jpg" alt="Fallout 4's Pip-Boy on the wrist in Starfield, STAT page" width="420"> | <img src="docs/media/pipboy-wrist-map-1216.jpg" alt="Pip-Boy MAP page with the Commonwealth outline" width="420"> |
| *Pip-Boy on the wrist, STAT page (16 Dec)* | *The MAP page (16 Dec)* |
| <img src="docs/media/lift-menu-special-1216.jpg" alt="Our green exit-lift menu with the S.P.E.C.I.A.L. stats" width="420"> | <img src="docs/media/sanctuary-from-lift-1216.jpg" alt="Sanctuary seen from the Vault 111 lift pad" width="420"> |
| *Our exit-lift menu: S.P.E.C.I.A.L. (16 Dec)* | *Sanctuary from the lift pad (16 Dec)* |
| <img src="docs/media/cryopod-start-choice-1124.jpg" alt="A converted Vault 111 cryopod with the start choice" width="420"> | <img src="docs/media/museum-of-freedom-hall-1217.jpg" alt="The converted Museum of Freedom hall" width="420"> |
| *The cryopod and the start choice (24 Nov)* | *The Museum of Freedom, Concord (17 Dec)* |

More in [docs/media/](docs/media/).

## How it works

```mermaid
flowchart LR
    A["Your Fallout 4 install<br/>plugins, archives, meshes,<br/>terrain, collision"] --> B["Converters<br/>Python: src/fo4sf, scripts"]
    B --> C["Record writers<br/>.NET + Mutagen: dotnet/"]
    C --> D["Starfield plugins<br/>and archives"]
    E["Papyrus scripts<br/>scripts/"] --> D
    D --> F["Your Starfield install"]
    G["SFSE plugins<br/>C++: sfse/"] --> F
    H["Launcher<br/>checks both games, load order,<br/>install and rollback"] --> F
```

Everything runs on your PC; nothing converted is uploaded. Installs keep a rollback
([`deploy_starfield.py`](scripts/deploy_starfield.py)); a test runner plays scripted rows and judges them from the
game's logs ([`scripts/game/`](scripts/game/)). Why it is hard: the games store plugins, terrain,
meshes, materials and collision differently ([FORMAT-GAP](docs/FORMAT-GAP.md), [PLAN](docs/PLAN.md)).

## The Starfield rebuild

To put Fallout's systems into Starfield we have to know what Starfield's program does. So its functions are being
written again as C++ that compiles to **exactly the same machine code** as the game. Equal bytes are the proof.

| | |
|---|---|
| Target | Starfield for PC, Steam, version 1.16.244 |
| Compiler | Microsoft Visual C++ 2019, version 16.11: `cl.exe` **19.29.30159**, x64 |
| Options | `/O2 /GS- /MD /EHsc /GR /W3` for every function. Some also use `/arch:AVX /fp:fast`, some `/GA`, some both |
| A function counts when | it compiles to the game's bytes, a different AI model or person than its author has reviewed it, and the owner has approved it |
| Progress, 31 Dec 2026 | 4,277 of the 8,176 functions on the board are accepted. Starfield has about 219,000 functions |

The work is handed out on a public [work board](https://fallout.callscope.dev/work/). A program writes a task sheet
for each function, a contributor's AI agent writes the C++, a checker compiles and compares it, a different
model or person reviews it, and the owner's approval makes it count. Anyone with a GitHub account can join: tell your agent
`Read https://fallout.callscope.dev/work/agent.txt and follow it. Ask me how many functions to claim first.`

Live numbers and the leaderboard: [fallout.callscope.dev](https://fallout.callscope.dev). The full description, with
how the compiler was identified and what Fallout 4's code is used for: [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md).
The board and checker programs are in [fo4sf/callscope](https://github.com/fo4sf/callscope). The rebuilt source is
in a private repository.

## Requirements

**You must own both games.** Your copies supply every model, texture, sound and record.

- **Fallout 4 with all its DLC** ([Steam](https://store.steampowered.com/app/377160/)). The tools only read its data.
  The version they are tested against is pinned in [docs/SETUP.md](docs/SETUP.md).
- **Starfield 1.16.244 on Steam** ([Steam](https://store.steampowered.com/app/1716740/)) with
  **[SFSE](https://github.com/ianpatt/sfse) 0.2.21**. SFSE does not support the Microsoft Store or Game Pass build.
- **Windows.**

## Install and testing

**Not ready for players.** Builds are tested only on the owner's PC. `main` has the Python launcher
([`scripts/launcher.py`](scripts/launcher.py)); the native Windows launcher used for the tests is not on `main` yet.
Anything to try will be announced in [issue #32](https://github.com/fo4sf/fallout-to-starfield/issues/32).

## Build from source

The checks use synthetic data and run without either game. You need **Python 3.12 or later** (CI uses 3.12):

```sh
git clone https://github.com/fo4sf/fallout-to-starfield.git
cd fallout-to-starfield
python -m pip install -r requirements-ci.txt
python scripts/guard.py                      # expected: "guard: ok"
python -m unittest discover -s tests -v      # expected: "OK" on the last line
```

The same steps as [`ci.yml`](.github/workflows/ci.yml). To convert your own games, copy `config.example.toml` to
`config.toml` (git-ignored), fill in your paths and follow [docs/SETUP.md](docs/SETUP.md). The record writers need
the .NET 9 SDK; the SFSE plugins are C++23 and build with xmake and
MSVC from Visual Studio 2022 (the current Pip-Boy plugin build used `cl.exe` 19.44.35229).
Every tool and version in one place: [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md).

## Repository layout

- [`src/fo4sf/`](src/fo4sf/): format readers, converters, the living-world model, the launcher.
- [`scripts/`](scripts/): build, deploy and test tools, Papyrus sources, the game test runner, the guard.
- [`dotnet/`](dotnet/): Mutagen-based plugin writers. [`sfse/`](sfse/): C++ plugins (Pip-Boy, combat keys, world
  border, probes) and the living-world simulation.
- [`tests/`](tests/): unit tests on synthetic files. [`docs/`](docs/): start at the [docs index](docs/README.md).
- [`tools/`](tools/): small helpers and the retired local agent team's tooling.

## Roadmap

The owner's order of work, as of 30 Dec 2026:

**The goal now:** one small area that plays well. Concord and the land around it, with raiders, loot, basic
survival and two groups living their own lives nearby.

- [x] Raiders that fight, die and drop Fallout loot
- [x] Food, healing and radiation
- [ ] Terminals, hacking and lockpicking
- [ ] Objects in containers, and items placed where Fallout 4 has them
- [ ] The cryo pod and the rest of the Vault 111 opening
- [ ] The living world: groups that move and act by themselves
- [ ] Skills, perks and levels
- [ ] Power armor and the rest of the Concord mission

Then the rest of the Commonwealth and the other games. Beside it the [Starfield rebuild](#the-starfield-rebuild)
goes on all the time. Full plan: [docs/ROADMAP.md](docs/ROADMAP.md).

## Contributing

Led by the repository owner and built with AI agents under [AGENTS.md](AGENTS.md); agents sign their work by name
(Claude, Codex, Gemini, Grok), and these are not separate human contributors.

Help is welcome with **format research** (Fallout 4 and Starfield formats, collision, Havok:
[issue #40](https://github.com/fo4sf/fallout-to-starfield/issues/40)), **code** (Python, C#, C++, Papyrus) and **docs**.
Read [CONTRIBUTING.md](CONTRIBUTING.md) first. **Never attach game files, extracted assets or converted output** to an
issue or pull request. AI reviewers: [docs/ai/for-ai-reviewers.md](docs/ai/for-ai-reviewers.md).

Follow along in [issue #32](https://github.com/fo4sf/fallout-to-starfield/issues/32) and the
[evidence log](docs/JOURNAL.md).

## Credits

Each project keeps its own license.

- **[Mutagen](https://github.com/Mutagen-Modding/Mutagen)** (GPL-3.0): reads and writes Bethesda plugins.
- **[CommonLibSF](https://github.com/libxse/commonlibsf)** and its plugin template (GPL-3.0): our SFSE plugins build
  against it.
- **[SFSE](https://github.com/ianpatt/sfse)** loads our plugins; **[xmake](https://github.com/xmake-io/xmake)** builds
  them.
- **Starfield Creation Kit** (Bethesda): the Papyrus compiler and Archive2, from the player's own install.
- **texconv** ([DirectXTex](https://github.com/microsoft/DirectXTex)), **[NumPy](https://numpy.org/)** and
  **[Pillow](https://python-pillow.org/)**: textures and images.
- **[xEdit](https://github.com/TES5Edit/TES5Edit)** and **[PyNifly](https://github.com/BadDogSkyrim/PyNifly)**:
  format references.

Similar projects built on the player's own game files:
[OpenMW](https://github.com/OpenMW/openmw) ·
[Daggerfall Unity](https://github.com/Interkarma/daggerfall-unity) ·
[Fallout 2 Community Edition](https://github.com/alexbatalov/fallout2-ce) ·
[Skyrim Together Reborn](https://github.com/tiltedphoques/TiltedEvolution) ·
[OpenRCT2](https://github.com/OpenRCT2/OpenRCT2)

## Legal

Unofficial; not affiliated with or endorsed by Bethesda Softworks, ZeniMax Media or Microsoft. Fallout, Starfield,
Pip-Boy, Creation Engine and related names are trademarks of their owners.

- **No game assets are included or distributed**: no game files, extracted files or converted output. What the
  tools build stays on your PC.
- [`docs/media/`](docs/media/) holds in-game screenshots, a few offline renders of converted Fallout 4 meshes, and
  maps. Some reports in `docs/` (JSON files of counts, cell lists and record names) are derived from Fallout4.esm.
  These show or describe Bethesda-owned material, are excluded from the project's license and give no permission
  for reuse.
- For offline, single-player use. Neither game's executable is modified.

Not legal advice: check the [Bethesda Terms of Service](https://bethesda.net/data/tos/en.html), the
[game EULA](https://bethesda.net/data/eula/en.html) and your local laws, and do not share game-derived output.

## License

The [MIT license](LICENSE) covers the project's original code and documentation only. It grants no rights to
Bethesda software, game assets, trademarks, screenshots or user-generated output. Third-party libraries keep their
own licenses. Four SFSE plugin projects declare GPL-3.0 in their `xmake.lua`: `FO4SFPipboyMenu`, `FO4SFCombat`,
`FOCCPing` and `FOCCSidecar`.

Security issues: see [SECURITY.md](SECURITY.md).
