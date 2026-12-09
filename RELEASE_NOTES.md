# WORSTFISH 1.3.1

Stockfish, but it plays the worst moves.

## Features added

- **Time-aware search.** The opening sweep in front of every move now scales with the clock: depth 2 with 4 candidates under 0.09 s, up to the full probe depth above 1.3 s.
- **Move Overhead option** (default 30 ms) reserves pipe/GUI latency before the clock is touched.

## Bugfixes

- **No more time losses.** Bullet, blitz and rapid clocks are now respected: per-move budget is capped against remaining time, and a hard deadline stops the search round if wall time runs out.
- Release zip rebuilt from the clean tree.
