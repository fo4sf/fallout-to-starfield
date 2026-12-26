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
[Requirements](#requirements) · [Build](#build-from-source) · [Roadmap](#roadmap) ·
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

Neither game's executable is changed; only data from your own Fallout games is carried across. The aim: Fallout 4's
Commonwealth first, then Fallout 3, New Vegas, parts of Fallout 76, survival and Warfare. Today the work is on
Fallout 4's start: Vault 111, Sanctuary and Concord.

FOSF was called FO4SF until December 2026. Plugin, script and file names inside the project (`FO4SFPipboyMenu`,
`FO4SF*.esm`) keep the old name so existing test installs keep working.

## Where it stands

*Updated 19 Dec 2026, from the test build on the owner's PC.* Much of the December work (the native launcher, the
new-game build NG-1 and the Pip-Boy map work) is on **local branches, not yet pushed**, so its evidence is not public
yet. The last converter and plugin change on `main` is 10 Dec 2026 (`f68dd8a`). `main` itself was updated again on
21 Dec 2026 (the front page, #881).

**In game** = seen on the owner's test PC; **offline** = code, specs and tests only. Rows follow the order of work.

| # | Area | State | Works | Main gaps | Notes |
|---|---|---|---|---|---|
| 1 | **Pip-Boy** | ![In game, with bugs](https://img.shields.io/badge/in_game-with_bugs-yellow) | Fallout 4's own Pip-Boy on the wrist | Wrist menu is not in the default player bundle (only `--with-pipboy`); probe and travel plugins are; not run from this checkout. PC notes: wrong tab, font and colour; hint keys dead | [ui](docs/ui/pipboy-c4-fixes.md) |
| 2 | **Vault 111 exit** | ![In game, with bugs](https://img.shields.io/badge/in_game-with_bugs-yellow) | New game → vault → lift → surface | Player bundle includes the new-game, gear-door and exit-lift plugins. The start enters the vault (`FadeHold` off). The script's fade call is 0.1 s and the load-menu wait is capped at 15 s. Vault armory loot stays out unless `--with-route-loot`; the new-game plugin can still place one pistol and 48 rounds, and this path is not run from this checkout. PC notes: about 20 to 22.5 s to fade in; vault items missing; then a walk to Sanctuary | [new game](docs/newgame/vault111-start.md) |
| 3 | **Terminals and locks** | ![Offline](https://img.shields.io/badge/offline-not_built-lightgrey) | Bobby-pin locks decided (19 Oct); not built | Terminal hack still open; no screen, no minigame | [notes](docs/research/framework/engine-mechanics.md) |
| 4 | **Power armor** | ![In game, with bugs](https://img.shields.io/badge/in_game-with_bugs-yellow) | Getting into a suit at Concord | Player bundle writes the plugin but omits the only placed frame (`--no-test-cell`); climb-in stages run only while the test switch is on; not run from this checkout. PC notes: fade instead of the climb-in; Starfield HUD | [power armor](docs/powerarmor/power-armor-core.md) |
| 5 | **Concord** | ![In game, with bugs](https://img.shields.io/badge/in_game-with_bugs-yellow) | Mission runs to "Clear Concord" | No Deathclaw; no report back; Preston silent | [mission](docs/mission/when-freedom-calls.md) |
| 6 | **Weapons** | ![In game, with bugs](https://img.shields.io/badge/in_game-with_bugs-yellow) | 10mm aims true; workbench opens | Musket crank to retest; hold pose off | [combat](docs/combat/combat-core.md) |
| 7 | **Missions** | ![In game, with bugs](https://img.shields.io/badge/in_game-with_bugs-yellow) | "Out of Time" runs; Codsworth appears | Codsworth spins; his dialogue is broken | [quests](docs/testing/quest-test-plan.md) |
| 8 | **The wider game** | ![Early](https://img.shields.io/badge/early-barely_started-555555) | Sanctuary and Red Rocket can be walked | Workshop bench and scrap are written (player bundle; kits only with the test switch on) and not run from this checkout; doors, survival, Warfare | [workshop](docs/workshop/workshop-camps.md) |

The findings of the owner's 19 Dec playtest are tracked privately for now; a public summary will follow. The
October playtest notes are in [docs/owner/playtest-issues.md](docs/owner/playtest-issues.md). Dated history up to
10 Dec: [docs/CHANGELOG.md](docs/CHANGELOG.md).

<details>
<summary><b>Earlier milestones (October and November 2026)</b></summary>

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

## Requirements

**You must own both games.** Your copies supply every model, texture, sound and record.

- **Fallout 4 with all its DLC** ([Steam](https://store.steampowered.com/app/377160/)). The tools only read its data.
  The version they are tested against is pinned in [docs/SETUP.md](docs/SETUP.md).
- **Starfield 1.16.244 on Steam** ([Steam](https://store.steampowered.com/app/1716740/)) with
  **[SFSE](https://github.com/ianpatt/sfse) 0.2.21**. SFSE does not support the Microsoft Store or Game Pass build.
- **Windows.**

## Install and testing

**Not ready for players.** Builds are tested only on the owner's PC. `main` has the Python launcher
([`scripts/launcher.py`](scripts/launcher.py)); the native Windows launcher is on a local branch, not yet pushed.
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
the .NET 9 SDK; the SFSE plugins build with xmake and MSVC.

## Repository layout

- [`src/fo4sf/`](src/fo4sf/): format readers, converters, the living-world model, the launcher.
- [`scripts/`](scripts/): build, deploy and test tools, Papyrus sources, the game test runner, the guard.
- [`dotnet/`](dotnet/): Mutagen-based plugin writers. [`sfse/`](sfse/): C++ plugins (Pip-Boy, combat keys, world
  border, probes) and the living-world simulation.
- [`tests/`](tests/): unit tests on synthetic files. [`docs/`](docs/): start at the [docs index](docs/README.md).
- [`tools/`](tools/): small helpers and the retired local agent team's tooling.

## Roadmap

The owner's order of work (5 Dec 2026; terminals later moved ahead of power armor):

- [ ] Pip-Boy
- [ ] Vault 111 exit
- [ ] Terminals, hacking and lockpicking
- [ ] Power armor and the Concord mission
- [ ] Weapons
- [ ] Missions
- [ ] The core: a first playable start, with the workshop, creatures and the rest of Act 1

Then the rest of the Commonwealth and the other games. Full plan: [docs/ROADMAP.md](docs/ROADMAP.md).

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
