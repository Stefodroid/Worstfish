# WORSTFISH 1.3.2

Stockfish, but it plays the worst moves.

## Features added

- **Deep veto.** After the candidate search, Stockfish's own deep best move (and anything within `Avoid Best CP` of it) is banned from the shortlist. Moves that would look "brilliant" to an analyser are vetoed the same way the obvious best move already was.
- Draws allowed again: stalemate, repetition and fifty-move are neutral, as normal chess.

## Bugfixes

- Time handling unchanged from 1.3.1: clock-aware root sweep, hard deadline, no flagged games.
