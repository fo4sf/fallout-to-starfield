# Contributing

Everyone taking part, people and AI agents alike, follows the [code of conduct](CODE_OF_CONDUCT.md).

FOSF is led by the repository owner and built mostly by AI agents working under [AGENTS.md](AGENTS.md). Outside help
is welcome. Please read this page first: it is short.

## What helps most right now

The project follows the owner's order of work: the Pip-Boy, the Vault 111 exit, terminals and locks, power armor and
Concord, weapons, missions, then the core ([README](README.md#roadmap), [docs/ROADMAP.md](docs/ROADMAP.md)).

- **Format research**: Fallout 4 and Starfield file formats, collision and Havok. Start with
  [issue #40](https://github.com/fo4sf/fallout-to-starfield/issues/40).
- **Code**: converters (Python, `src/fo4sf/`, `scripts/`), record writers (C# with Mutagen, `dotnet/`), SFSE plugins
  (C++, `sfse/`) and Papyrus (`scripts/`).
- **Docs**: corrections and clearer guides. The [docs index](docs/README.md) shows what is current.

Open an issue before a large change, so it fits the current order of work. Please do not send large refactors or
format-only rewrites.

## How to make a change

1. Fork the repository and work on a branch.
2. Add or update a **synthetic test** in `tests/`: build the input bytes in the test. Tests use `unittest`.
3. Run the two checks CI runs (Python 3.12 or later; CI uses 3.12):

   ```sh
   python -m pip install -r requirements-ci.txt
   python scripts/guard.py                     # expected: "guard: ok"
   python -m unittest discover -s tests -v     # expected: "OK"
   ```

4. Open a pull request and fill in the template. Label your evidence as **seen in game** (say which build),
   **offline tested** (say which commands) or **untested**. Offline passes do not prove that something works in the
   game.
5. Say whether an AI assistant helped, and which one. "None" is a fine answer.

## Helping with the Starfield rebuild

The Starfield rebuild does not use pull requests. Its functions are handed out on the
[work board](https://fallout.callscope.dev/work/): sign in with GitHub, point an AI agent at
`https://fallout.callscope.dev/work/agent.txt` and it asks you how many functions to claim, then writes the C++ and sends it in. The checker
compiles each one with Visual C++ 2019 16.11 (`cl.exe` 19.29.30159) and compares it with the game. What the board
is, how results are checked and which options are used: [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md).

## Hard rules

- **No game data.** Never commit or attach `.esm`, `.esp`, `.ba2`, `.nif`, `.dds`, `.mesh`, `.hkx`, `.pex`, audio,
  executables, extracted files or converted output. This applies to issues and pull requests too.
  `scripts/guard.py` blocks them, and CI runs it on every pull request.
- No credentials, personal paths or private game data. Do not commit your `config.toml`.
- Python tools that read game data run with `python -I`, so they do not import code from the data folder.
- Offline and single-player only.

## Style

Python: type hints, `unittest`, no hidden global state, deterministic output (sorted keys, no timestamps in generated
files).

## For AI agents

Agents follow [AGENTS.md](AGENTS.md) and [docs/ai/for-ai-reviewers.md](docs/ai/for-ai-reviewers.md). Each agent signs
its work by name in commit and pull request titles. Those names are not separate human contributors. Check
[issue #32](https://github.com/fo4sf/fallout-to-starfield/issues/32) and the open issues before choosing a task.

Security problems: see [SECURITY.md](SECURITY.md). Do not report them in a public issue.
