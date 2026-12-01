---
"invana": minor
---

The assistant follows the open board: each board opens on its own conversation.

- **Opening a board** shows that board's conversation. A board with none yet shows an empty one, and
  its first question makes that conversation the board's own. Leaving every board goes back to the last
  conversation used off a board.
- **New conversation** leaves the open board: the tabs stay, none is picked, and the first answer
  makes a new board and opens it. Picking another LLM does the same, since one LLM serves a session.
- **History** opens a board's conversation together with its board; a conversation without a board
  opens with no board open.
- **The engine holds it.** `GET …/boards/{board}` carries `session_id` and each session in
  `GET …/assistant/sessions` carries `board`. A turn on a board linked to another session, or asked
  in another board's session, is refused with `409 assistant.board_conversation` before any LLM is
  called.
