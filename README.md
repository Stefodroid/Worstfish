# WORSTFISH

**A UCI chess engine that is trying to lose.**

WORSTFISH runs the newest Stockfish underneath, asks for an evaluation of
every legal move, and deliberately plays the one that is worst for itself —
hanging queens, opening its own king, walking into mate nets. Load it in any
app that supports UCI engines and watch it get checkmated.

It behaves like a normal engine: it reads the clock, honours `go depth`,
`go movetime`, `go infinite`, `stop`, `ponderhit` and `searchmoves`, and every
option in the engine list does what its name says. It just spends its search
time looking for new ways to lose.

```
1. e4 f5 2. exf5 g5 3. Qh5#  1-0
```

Three moves. That is the whole product.

## Download

Grab the latest `worstfish-vX.Y.Z.zip` from
[Releases](../../releases), unpack it anywhere, and point your chess app at
`worstfish.exe` with protocol **UCI**.

The zip contains the engine, the Stockfish binary it drives, a Python
launcher and the config file. No install, no dependencies.

## What's in the repo

| Path | Purpose |
|---|---|
| `worstfish.exe` | The engine (built with PyInstaller, self-contained). |
| `worstfish.py` | Source. Python 3.10+, `pip install chess`. |
| `worstfish.bat` | Python launcher, for apps that prefer a `.bat`. |
| `worstfish_config.json` | Defaults — depth cap, candidates, suicide weight. |
| `stockfish/stockfish.exe` | Stockfish 19 universal (GPLv3, see `stockfish/Copying.txt`). |
| `tools/selftest.py` | Plays a full game, asserts WORSTFISH gets mated, saves PGN. |
| `tools/quality.py` | Audits centipawn loss vs Stockfish's best move. |
| `tools/timing.py` | Prints per-move wall time for a short game. |

## How it chooses moves

1. **Root sweep** — Stockfish scores every legal move with a MultiPV search.
2. **Ban the best** — the engine's own top move, and anything within
   `Avoid Best CP` of it, is excluded outright. It cannot play the best move
   even if it wanted to.
3. **Shortlist** — the N worst remaining moves become candidates.
4. **Iterative deepening** — each candidate's child position is searched by a
   pool of Stockfish workers, shallow first, then deeper every two plies until
   the time budget or `go depth` limit is spent.
5. **Misery bonus** — exposed king squares, opponent checks and mate threats
   against us subtract extra centipawns.
6. **Play the bottom** — the lowest-scoring candidate wins. Draws are
   penalised, delivering mate is never allowed.

Only forced replies (one legal move, a forced recapture) can ever look decent.

## Time controls

- `go wtime 300000 btime 300000 winc 2000 binc 2000` — allocates
  `remaining / movestogo + 0.8 * increment`, capped at 15 s per move.
- `go movetime 1500` — uses up to 1.5 s.
- `go depth 18` — searches exactly to depth 18, no clock involved.
- `go infinite` + `stop` — deepens until stopped, then answers.
- `go ponder` + `ponderhit` — ponders, then switches to clock mode.
- `go searchmoves ...` — restricts the candidate pool.

Set the app's own depth or time control like you would for Stockfish and the
engine follows it. Bullet games get shallower checks; long games get the full
30-depth cap and more precise self-destruction.

## Options

Standard:

| Option | Default | Effect |
|---|---|---|
| `Hash` | 128 | Per-worker hash size (MB). |
| `Threads` | 2 | Per-worker Stockfish threads. |
| `Ponder` | false | Ponder support. |

Worstness knobs:

| Option | Default | Effect |
|---|---|---|
| `Worst Depth` | 30 | Maximum search depth per candidate. `go depth` overrides it. |
| `Probe Depth` | 7 | Depth of the first sweep across all legal moves. |
| `Candidates` | 16 | How many of the worst moves get deep re-checks. |
| `Avoid Best CP` | 25 | Ban moves within this many centipawns of the best move. |
| `Workers` | 3 | Parallel Stockfish processes (3 workers × 2 threads). |
| `Random CP` | 6 | Random jitter among near-equally awful moves. |
| `Suicide Weight` | 60 | Centipawns subtracted per unit of king exposure. 0 = pure worst-eval move. |
| `Check Bonus` | 20 | Bonus for giving the opponent checking chances. |
| `Stockfish Path` | `stockfish/stockfish.exe` | Swap in a different Stockfish build. |

## Adding it to a chess app

Any UCI host works: add engine → browse to `worstfish.exe` → protocol UCI.

- **Cute Chess / cutechess-cli**: `cutechess-cli -engine cmd=worstfish.exe proto=uci`
- **Arena**: Engines → Install New Engine → select `worstfish.exe` → UCI.
- **BanksiaGUI**: Engines tab → Add new engine → `worstfish.exe` → UCI.
- **Lucas Chess**: Engines → New engine → UCI → browse to the exe.
- **lichess-bot and friends**: command points at `worstfish.exe`, protocol `uci`.
- **python-chess**: `chess.engine.SimpleEngine.popen_uci("worstfish.exe")`

Apps that refuse `.exe` can point at `worstfish.bat` instead.

## Build from source

```bash
python -m venv .venv
.venv\Scripts\pip install chess pyinstaller
.venv\Scripts\pyinstaller --onefile --console --name worstfish worstfish.py
```

The resulting exe must sit next to `stockfish\stockfish.exe` (or set the
`Stockfish Path` option / config to the binary's location).

## Verify it loses

```
.venv\Scripts\python.exe tools\selftest.py
```

Plays a full game against Stockfish depth 6, asserts the game ends with
WORSTFISH checkmated, writes the PGN to `games/`.

```
.venv\Scripts\python.exe tools\quality.py
```

Audits 10 positions: compares WORSTFISH's move against Stockfish's best and
prints the centipawn loss per move. Sample run: one 165 cp mistake, five
blunders between 566 and 961 cp.

## License

WORSTFISH source code: **MIT** — see `LICENSE`. Free for anyone to use, copy,
modify, merge, publish, distribute, sublicense and sell.

Bundled Stockfish 19: **GPLv3** — see `stockfish/Copying.txt`,
`THIRD_PARTY_NOTICES.md` and <https://www.stockfishchess.org>. Stockfish is
copyright the Stockfish developers.

## Credits

- Engine design and the worst-move logic: WORSTFISH contributors.
- Evaluation: [Stockfish](https://github.com/official-stockfish/Stockfish) 19.
- Move generation: [python-chess](https://github.com/niklasf/python-chess).
