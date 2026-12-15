# The person's models live on their own computer

ADR 0009 lets each person answer the AI panel with their own model: a key,
a model in the lab, or a CLI they are signed in to (Claude Code, Codex,
Gemini CLI, Qwen Code). Keys were kept on the lab's server, encrypted, and
the server called the model. The CLIs worked only in the desktop app's own
window. A desktop app that had joined a lab server shows the server's pages
through its relay (`app/relay.py`), so there they were always greyed out,
though the CLI sat on the same computer as the window.

What was decided:

- **The desktop app keeps everything about a person's models; the server
  keeps the conversations.** Accounts (several per provider, CLI accounts
  each in a folder of their own), keys, the order to fall back in, and
  what each account used are kept on the person's computer
  (`app/ai_accounts.py`), never in a lab's database nor in any copy of it.
  A lab's server keeps the conversations and decides what its lab allows.
  Keys saved on a server before are shown so the person can add them on
  their computer and remove them from the server. The server no longer
  saves or uses a key.
- **Every call to a model goes out from the person's computer.** In a
  relayed window the server does everything a turn needs except call the
  model. It makes the turn's Propose-only token, writes the panel's
  instructions and the conversation so far, and keeps every step. The
  desktop calls the model (a CLI, a key, a model on the lab network),
  sends tools to the lab server's `/api/v1` and `/api/v1/mcp` with that
  token, and sends the steps back (`app/ai_relay.py`). A browser's panel
  answers only with a model in the lab that the server reaches.
- **The server checks each model before it is called.** The desktop says
  which model it is about to call (its provider, and the address of a
  server of the lab's own or another; never a key), and the server applies
  the lab's policy to it as to a turn it runs itself (`ai_settings.refusal`:
  the cloud providers an admin approved for this person), including for a
  model that takes over from another.
- **The next model takes over when one is out of quota.** The first in
  the person's list that can answer does. When its account hits its own
  monthly limit, or the provider says it is out of quota or credit or has
  had too many requests, the next takes over and the panel says which.
- **The relay speaks for its computer, and the token passes through it,
  never the page.** It reports its CLIs in a header that the server
  believes only on a request signed in with a device token. The turn comes
  back in the answer to the page's own request, and the relay takes it out
  before the page sees it.
- **Steps go one way, as requests from the desktop.** Lab servers run
  several worker processes, so nothing waits in one process for the
  desktop: each step is its own request, kept as it arrives, with a beat
  every two seconds whose answer carries Stop.

This is a protocol between versions: `X-BioManager-Local-AI` (with `v`),
`X-BioManager-Local-Turn`, `local_turn`, the `model` step and
`/api/devices/ai-turns/<id>` must keep working between a newer server and
an older desktop and the other way round. A desktop that doesn't send the
header is told to update. A server that doesn't know it ignores it.
