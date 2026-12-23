# Review file

`schema, game, player, seat, names[4], room (ippan|joukyuu|tokujou|houou), hanchan, dan
(Tenhou index: 10 = 1-dan, 13 = 4-dan, 16 = 7-dan), rate, final_scores[4], place (1-4), decisions[]`

Decision:

| field | meaning |
|---|---|
| `id` | `<game>:<n>` |
| `kind` | `turn` (our 14-tile turn, also after our own chi/pon) or `call` (react to someone's tile) |
| `trigger` | null, or `{type, actor, pai}` of the tile we may react to |
| `board` | what we could see: `bakaze, kyoku, honba, kyotaku, oya, scores[4], dora_markers[], seat, tiles_left, turn, hand[], drawn, players[4]{seat, melds[{type,tiles,called,from}], river[{pai,tsumogiri,riichi,called}], riichi}` |
| `shanten` | 0 = tenpai, after our best discard when we hold 14 tiles |
| `actual` / `best` / `best_mortal` | our move, Miai's, Mortal's |
| `judges_agree`, `mistake` | see `engine/review.py` for the rule |
| `loss` | estimated pt our move cost (game end bonus 30/15/0/-45, the 7-dan Houou ratio) |
| `value` | expected pt of the game at this point |
| `options[]` | best first: `action, p_miai, p_mortal, loss, win` (chance to win the hand), `win_points` (mean size), `judges{A,B,H}{p, loss}` (Miai's other styles) |
| `danger{tile}` | for tiles we hold: `p` (chance of dealing in right now), `points`, `by_seat` |
| `hands{seat}` | the other players' real tiles, shown only after answering |
| `tenpai{seat}` | chance that opponent is tenpai |

Actions: a tile (`5m`, red `5mr`, honors `E S W N P F C` with P = haku, F = hatsu, C = chun),
`riichi:<tile>`, `chi_low|chi_mid|chi_high` (called tile is lowest/middle/highest), `pon`, `kan`,
`win`, `abort` (nine terminals), `pass`.

Practice games (the table host's) use the same format, with `practice: true`,
`finished`, and `fixed` on each decision (taken back). `actual` is the first choice.
A play-out (one real hand replayed from a decision, `position.py`) also has `from`: the id of
that decision.
