# WORSTFISH 1.3.3

Stockfish, but it plays the worst moves.

## Features added

- Deep veto pass: Stockfish's own best move at the deepest reached depth, and anything within `Avoid Best Centipawns` of it, is banned from the shortlist.
- Draws allowed: stalemate, repetition and fifty-move are neutral.

## Bugfixes

- Time handling kept from 1.3.1: clock-aware root sweep, hard deadline, no flagged games.
- Rebuilt exe and release assets from the current source.
