# AI inside BioManager, on each person's own model

Until 3.0, BioManager had no AI inside it (`docs/plans/ai-assistants.md`): people
used an assistant elsewhere (Claude, ChatGPT, Cursor and the like) that
reached the lab through the MCP server and a Propose-only token, and approved
what it proposed in Proposed changes. Labs asked for the assistant in the
window, beside the page they were looking at, without leaving the app. 3.0
adds the AI panel (`docs/plans/ai-inside.md`), on the same foundations: the
action catalogue, proposals, the assistant tools and the Propose-only token.

What was decided:

- **The person's own model, never the lab's or BioManager's.** Each person
  chooses who answers: a model on their computer or the lab network (Ollama,
  LM Studio, vLLM, SGLang), their own API key (Anthropic, OpenAI, Gemini,
  DeepSeek, Qwen, Kimi, GLM, Doubao, OpenRouter or any OpenAI-compatible
  server), or, in the desktop app, a CLI they are already signed in to
  (Claude Code, Codex, Gemini CLI, Qwen Code) on their own subscription.
  BioManager sells no AI, holds no lab-wide key, and never holds a CLI's
  sign-in.
- **Records change only by proposal.** Each turn acts with a Propose-only
  token made for that turn and deleted after it, with the person's own
  permissions: the panel can read what they may read and propose, never
  apply. A proposal is approved or discarded on its card in the panel, or in
  Proposed changes, as any other; approved, it is one batch in Batch history,
  undone as one.
- **Only models in the lab until an admin allows others.** A lab allows
  models on its own computers and network (`ai_models` "local") until an
  admin chooses "any provider"; the panel says where each message goes
  ("Goes to DeepSeek, China"). An admin can switch the panel off for the lab
  and remove everyone's keys, but can't read or use any of them.
- **Keys are kept on the server, encrypted** (`ai_keys`, EncryptedText),
  shown only by their last four characters, blanked in every copy of the
  lab, and removed when the account is disabled.
- **Conversations are their person's own.** History lists only one's own;
  one not kept is deleted 90 days after its last message, and none is in a
  copy of the lab or the server's backups.
- **On by default from 3.0.** A lab that never chose has the panel on, with
  models in the lab only: until someone chooses a model it answers nothing,
  and nothing leaves the lab unless an admin allows it.

## Consequences

- The MCP server and remote connector stay: an assistant elsewhere and the
  panel use the same tools and the same proposals, so what one can do the
  other can.
- Every action needs a test that applies it, which `tests/test_ai_scenarios.py`
  runs again through the panel's proposals; a new action without one fails.
- A provider is one adapter in `app/ai_providers.py` (or a driver in
  `app/ai_cli.py`) and one entry in `ai_settings.PROVIDERS`; the rest of the
  panel doesn't change.
- What the plan leaves for after 3.0 (the notebook co-writer, the Planner,
  splitting work into days, memory) builds on this without changing it.
