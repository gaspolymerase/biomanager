# Plan: AI inside BioManager (3.0)

Status: steps 1–3 of *Order of work* built for 3.0 (PRs 201–207: settings and
models, the panel, proposals in the panel, History); the rest is still to
come. Proposed 2026-12-10.

This reverses one line of `ai-assistants.md` ("BioManager gets no AI inside
it"). Everything that plan built stays and becomes the foundation: the action
catalogue, proposals, the Propose-only token, `app/assistant_tools.py` and the
MCP server. What changes is that the person no longer has to leave
BioManager for another app: the assistant lives in the window, on the
person's **own** subscription or computer, and works on the page they are
looking at. The decision is an ADR (`docs/adr/0009-ai-inside-on-the-persons-own-model.md`).

Borrowed from BioAnalyst (`~/Code/bioanalyst`): who runs the model
(`benchanalyst/providers.py`: local / Claude Code / Codex, the app never
holding a CLI's sign-in), the live feed of what the agent is doing
(`livefeed.py`), the status card with a step checklist and the dashed
"working here" outline (REDESIGN §4.3), and "Use this next time?" — nothing
remembered silently (`keep.py`).

## In short

- A round **AI button** floats in the bottom-right corner of every page
  (⌘J / Ctrl+J). It opens the **AI panel**, a side panel that slides in on
  the right and pushes the page over rather than covering it.
- The person picks **whose model** answers: a CLI they are already signed in
  to (Claude Code, Codex, Gemini CLI, Qwen Code), an API key of their own
  (US and Chinese providers), or a model running on their computer or the lab
  network (Ollama, LM Studio, vLLM, SGLang). BioManager sells no AI and holds
  no lab-wide key.
- **What the AI is doing shows on the page as it happens**: the records it
  reads get a soft teal outline, the ones it means to change show their new
  value as a ghost beside the old one, events it plans appear dashed on the
  calendar.
- **Changes to records are proposals**, shown as cards in the panel with
  **Approve**, **Discard** and a reply box to ask for a different version —
  approved right there, without going to Proposed changes.
- **The notebook is the exception**: the AI writes straight into a page the
  person may edit, as a live co-writer with its own cursor, tinted until the
  person touches it, undone in one step. No approval asked.
- **Plan an experiment from scratch**: from a goal to animals, groups,
  numbers, breeding, a day-by-day regimen, to-dos and the whole calendar, as
  one proposal; each step links to the guide's new page *Plan a mouse
  experiment*.
- **Work split into days**: big jobs are broken into day-sized tasks and
  spread over the calendar so no day is overloaded; to-dos written in passing
  ("need to genotype 102 next week") are noticed and offered as cards.
- **A profile and memory per person**: the experiments they usually run,
  their strains, hours and habits, worked out from their records and from
  what they chose to keep. Every item can be seen, edited and deleted.

## Panel or separate window?

**A side panel, with a full-page Planner for long sessions. Not a separate
window.**

BioAnalyst puts its composer under the analysis because there the analysis
*is* the page: one task, one stage, and its own redesign rejected a chat on
the right because it would fight the figure panel for space (REDESIGN §4.2).
BioManager is the opposite: the AI acts **on** whatever page is open — a
cage sheet, the calendar, a notebook page, an experiment. That needs both
side by side:

| | Side panel (right) | Separate window (BioAnalyst-style) |
| --- | --- | --- |
| Live highlights on the page | Seen as they happen | Hidden behind the other window, or need two windows arranged |
| Knows what you are looking at | Yes, the page is the context | Has to be told |
| Approve beside the record it changes | Yes | Switch windows |
| Phones and the web app on a lab server | Becomes a bottom sheet | No second windows in a phone browser |
| Room for a long planning session | Narrow (380–520 px) | Plenty |

The last row is the panel's one weakness, so the panel has an **expand**
button that turns it into the **Planner**: a full page laid out like
BioAnalyst's three panes — the conversation in the middle column with the
composer at the bottom, the plan on the right (groups, timeline, calendar
preview), the left sidebar as usual. Plan an experiment opens there; quick
work stays in the panel. Collapsing the Planner returns to the panel with the
conversation intact.

```
 ┌ sidebar ┬──────────── the page ─────────────┬──── AI panel ────┐
 │         │  Cage 88  ░teal outline░ reading  │ ● Planning TMX… │
 │         │  #14  F  Cre+  → moving to 91 ┊ghost│ ✓ Find animals  │
 │         │  #15  F  Cre+  → moving to 91 ┊ghost│ ● Check numbers │
 │         │                                   │ ┌ Proposal ────┐ │
 │         │                                   │ │ 7 changes    │ │
 │         │                                   │ │ ⚠ 1 warning  │ │
 │         │                                   │ │[Approve][…]  │ │
 │         │                                   │ └──────────────┘ │
 │         │                                   │ [ Ask…      ⏎ ] │
 └─────────┴───────────────────────────────────┴──────────────────┘
                                                        (●) ← AI button
```

The panel is on the right, next to the button that opens it; the left is
BioManager's sidebar. Proposal cards are in the panel, on the right
(decided 2026-12-10).

## 1. Whose model

One setting per person, **Settings → AI**, with the provider's status as in
BioAnalyst (Ready / Not signed in / Unreachable) and, beside each, where the
lab's data goes: "stays on this computer", "goes to Anthropic (US)", "goes to
DeepSeek (China)". A lab admin can limit which kinds are allowed (Lab setup →
AI: off / local only / any), since some institutions forbid sending records
to some providers.

### 1a. CLIs, on the person's own subscription (desktop app only)

The CLI runs on the person's computer under their own sign-in; "Sign in"
starts the CLI's own login, and BioManager never sees a token (as
`providers.sign_in`).

| CLI | Provider | Notes |
| --- | --- | --- |
| Claude Code (`claude`) | Anthropic | Pro/Max subscription |
| Codex (`codex`) | OpenAI | ChatGPT Plus/Pro |
| Gemini CLI (`gemini`) | Google | free tier or Google AI subscription |
| Qwen Code (`qwen`) | Alibaba (China) | Qwen account; a Gemini CLI fork, same driver |

Better than BioAnalyst's JSON envelope: all four speak MCP. BioManager starts
the CLI headless with **its own MCP server attached** (the local `mcp/`
server, or `/api/v1/mcp` with a short-lived Propose-only token for this
conversation), and reads the CLI's streamed JSON events. Tools are then
native, not parsed from text, and every tool call arrives as it starts — which
is what drives the live highlights. Each CLI's flags and event format are
checked at build time; the driver is small per CLI. Each person runs their
own CLI under their own sign-in, for their own work, from an open-source app
that holds none of their credentials (decided 2026-12-10: no extra terms
check needed).

A desktop app connected to a lab server works the same way: the CLI runs on
the person's computer and reaches the lab server through `/api/v1/mcp`.

### 1b. API keys of the person's own

Two adapters cover nearly everything, because most providers offer an
OpenAI-compatible endpoint and several an Anthropic-compatible one:

| Region | Providers (preset base URL and model list) |
| --- | --- |
| US | Anthropic (Claude), OpenAI, Google Gemini, xAI; OpenRouter for the rest |
| China | DeepSeek, Qwen (阿里云百炼 DashScope), Kimi (Moonshot), GLM (智谱), Doubao (火山方舟), MiniMax |
| Any | "Other, OpenAI-compatible": a base URL, a key, a model |

- Adapters: Anthropic Messages, OpenAI Chat Completions (streaming and tool
  calls in both). Gemini through its OpenAI-compatible endpoint first, its
  own API only if that falls short.
- The key belongs to the person. On the desktop app it is kept in the
  system keychain. **On a lab server it is kept on the server** (decided
  2026-12-10), safely:
  - encrypted at rest with `security.encrypt_text`, as Google Calendar
    tokens are (the server's secret key; never stored or logged in plain text);
  - write-only: after saving, the page shows only its last four characters
    and **Replace** / **Remove**; no route ever returns it;
  - decrypted only in memory for a call made in its owner's own
    conversation; an admin can't use, read or export it, and a lab admin can
    only remove everyone's keys at once (Lab setup → AI);
  - sent only to the provider's own address preset for it (or the base URL
    its owner typed), over HTTPS;
  - in the database dump only as cipher text, and the dump is also locked
    with the lab key (`app/lab_key.py`); deleted with the account;
  - each use is counted (tokens, time) for its owner, never with the prompt.
- A conversation shows its token use, so a person paying per token sees it.

### 1c. A model on this computer or the lab network

Ollama, LM Studio, vLLM, SGLang or llama.cpp's server: an OpenAI-compatible
base URL, refused unless it is this machine or a private address (BioAnalyst's
`agent.check_local`). Nothing leaves the lab. The model must call tools; the
settings page says which local models do this well (Qwen3, GLM-4.x,
gpt-oss and the like) and warns that small models make more mistakes. The
lab can run one shared model on its server and offer it to everyone.

### 1d. One agent, one set of tools

All providers drive the same tools: `app/assistant_tools.py`, called
in-process with the person's own permissions exactly as `app/mcp_http.py`
does, so the in-app AI can do nothing the API wouldn't. For 1b and 1c,
BioManager runs the tool loop itself (`app/ai/agent.py`); for 1a, the CLI
runs it and BioManager is its MCP server. A new tool added for outside
assistants is in the panel at once, and the other way round.

## 2. The AI button and panel

- The button: 52 px, BioManager teal, bottom-right, 24 px from the edges,
  above toasts and the save bar; a small ring spins while the AI works and a
  dot shows a proposal waiting. Hidden when printing and on cage-card pages.
  On phones it sits above the bottom bar and the panel becomes a bottom sheet.
- Opening it puts **the page as context**: a chip "Cage 88" or "Calendar ·
  December" or "Notebook · 2026-12-10" above the composer, removable. Selected
  rows on a sheet become the context ("these 12 mice").
- The panel keeps the conversation when moving between pages; past
  conversations are under History. Width 380–520 px, resizable, remembered.
- Above the composer, BioAnalyst's **status card**: the step it is on in
  bench words ("Find the animals", "Work out animals per group", "Draft the
  calendar"), a checklist (✓ ● ○), and Stop. Messages typed while it works
  wait their turn or steer it.
- Starters for the page: on the calendar "Plan my week", on an experiment
  "What's next", on a notebook page "Write up today", on a cage "What's due
  here".

## 3. Showing what the AI does, live

Every tool call is an event in the conversation's feed (as `livefeed.py`):
`reading`, `will_change`, `proposed`, `applied`, `writing`. Each names the
records it is about by the references `resolve` returns (`{"kind": "cage",
"id": 412}`).

- Pages mark their records with `data-ref="cage:412"` on rows, cards,
  calendar events and notebook blocks. A small script on every page listens to
  the feed and outlines what matches:
  - **reading**: a soft teal outline that fades;
  - **will change**: an amber outline, and the new value as a ghost beside
    the old ("Cage 88 → 91");
  - **planned on the calendar**: the event drawn dashed and tinted on the
    real calendar, before it exists;
  - **applied**: a brief green flash after Approve;
  - **writing** (notebook): the AI's cursor and the text appearing.
- A record not on the page shows as a chip in the panel ("Cage 88 ↗"). A
  **Follow along** switch lets the AI take the page there itself (to the
  calendar while it plans the calendar).
- Transport: the panel reads the feed with `GET /api/ai/conversations/{id}/feed?since=<seq>`
  (long-poll, as BioAnalyst's `/api/runs/{id}/live`), which works behind every
  proxy a lab server sits behind; server-sent events where available.

## 4. Proposals, reacted to in the panel

Records other than notebook text change only through proposals, as today.
What is new is where they are decided:

- A proposal appears as a card in the panel: the summary BioManager wrote,
  warnings first, "Show each change" (before → after), and **Approve**,
  **Discard**, and a reply box: "not cage 91, use 93" sends it back, the AI
  sends a corrected proposal with `replaces`, and the card updates in place.
- Approving runs the existing approval (`app/proposals.py`): one batch, in
  Batch history as "(via AI · Claude Code)", undoable as one.
- Proposals from the panel are also on Proposed changes, so nothing differs
  for the rest of the lab.
- The panel's conversation gets its own Propose-only token behind the
  scenes, expiring with the conversation; nothing the AI does can apply a
  change.

## 5. The notebook: written directly

The person asked for this, and the notebook is where it is safest: the text is
theirs, it has history, and it is undone like typing.

- When the person asks ("write up today", "add the protocol for the TMX
  injections", "turn my notes into a methods paragraph"), the AI writes into
  the open page **through the page's own Yjs document in the browser**, as a
  collaborator: `y-prosemirror` with its own cursor ("AI · Claude") through
  the collaboration cursor the notebook already uses. The text streams in.
- AI-written blocks carry a mark (a faint teal edge and "AI" on hover) until
  the person edits them or presses **Keep**; **Undo AI's writing** removes
  everything from that turn in one step. The page's history records it.
- Only pages the person may edit, and **never a signed page** (signing
  stays a person's act). Another person's page is a proposal, as today.
- A page that is not open: the pending-insert path from `ai-assistants.md`
  §5 (claimed by the next editor that opens it), or written on the server
  where the page was never edited live.
- Lab setup → AI has a switch to turn direct notebook writing off for the
  lab, which makes notebook text a proposal too.

## 6. Plan an experiment from scratch

Opens in the Planner (full page). It follows the `design_experiment` prompt
already in `app/assistant_tools.py`, now with a screen of its own:

1. **The goal** in the person's words. The AI asks what the records and goal
   don't say, all at once: model, groups and controls, readout and its days,
   start date, who does what.
2. **The animals**: `availability`; if short, `breeding_plan` with the dates
   by which matings must be set up.
3. **The numbers**: `power_analysis` (SD from a past experiment's readouts
   where there is one), `randomize` (balanced, seeded).
4. **The regimen**: from the lab's saved regimens; doses only from a regimen
   or a cited source. Literature found is cited. The IACUC check is left to
   the person, and the plan says so.
5. **The plan** on the right: groups, a timeline from the first mating to
   the last readout, each day's work, and the calendar it would make, drawn
   as ghosts on a small calendar.
6. **One proposal**: the experiment (*planned*), breeding cages and moves,
   to-dos due when they must be done, calendar events and instrument
   bookings. Its steps become due once the person presses **Start**
   (`app/experiment_plan.py`).

Each stage links to the matching section of a new guide page, **Plan a mouse
experiment** (`site/guide/plan-a-mouse-experiment.html` and `site/zh/guide/…`):
the question and hypothesis; ARRIVE 2.0 and PREPARE; animals per group and why
not to guess; randomising and blinding; controls; breeding lead time;
the regimen and welfare end points; the IACUC protocol; turning it into a
calendar. The AI's instructions are drawn from the same page, so what it says
and what the guide says agree. External links: ARRIVE 2.0, PREPARE, and the
NC3Rs Experimental Design Assistant.

**Updating the whole calendar** when a plan changes ("move the start a week
later", "the scope is booked on day 14"): the AI proposes the experiment's
start date change and every dependent event, to-do and booking moved, shown
as ghosts first, one Approve.

## 7. Work split into days

"BioManager computes; you talk" holds here too: the model decides **what**
the pieces of a job are, BioManager decides **when**.

- New compute tool `schedule_work` (`app/work_split.py`), deterministic:
  given tasks with durations, fixed days (an injection on day 3 can't move),
  windows (weaning at P19–P23, genotyping before weaning), order (tail clips
  → PCR → gel → record) and bookings, it places them on the person's days
  within their working hours, keeping each day under a limit and avoiding
  weekends unless needed. It returns the days, each day's load, and what
  didn't fit and why.
- The AI breaks a job into steps with minutes each ("genotype 40 pups": tail
  clips 60 min, PCR set-up 45, gel 90, recording 30), from the person's
  profile and past timings where there are any, and asks when unsure.
- **Noticing work**: as the person writes in the notebook or the day's log,
  phrases that are to-dos ("need to genotype 102 next week", "order more
  tamoxifen") are offered as small cards in the panel ("Add as a to-do,
  Tuesday?"). Never added without a click. Off by default, one switch.
- **An overloaded day**: on the calendar the AI can say "Thursday has 9 h of
  work; move the PCR to Wednesday?" as a proposal.

## 8. Profile and memory

Two kinds, both per person, private to them, and both sent to the model only
in that person's conversations.

- **Worked out from the records**, not stored: a tool `my_patterns` returns
  the experiments the person runs most (by regimen and design), strains and
  lines they work with, their usual days and hours (from step records), how
  long jobs took. Always current, nothing to keep in step.
- **Kept on purpose** (`ai_memories`): after the person corrects or
  confirms something worth reusing ("I always inject at 75 mg/kg",
  "write my notebook in Chinese", "Rack C is mine"), the panel asks **Remember
  this?** with Only now / Remember. Each memory keeps its source
  conversation and date. Settings → AI → **What the AI knows about you**
  lists the profile and every memory, editable and deletable, with **Forget
  everything**.
- The profile's fixed fields: role, organisms, usual experiments (picked
  from the lab's regimens or written), working days and hours, language for
  replies and for notebook text, writing style for the notebook.
- Each conversation gets the profile and the memories relevant to it (by
  record kind and words), not all of them.

## 9. Privacy and safety

- What the person types, the records the AI reads and the memories it gets
  go to the provider they chose, and the panel says which ("Goes to DeepSeek,
  China"). A local model sends nothing out.
- Lab admins: AI off / local only / any; which providers; direct notebook
  writing on or off; noticing to-dos on or off.
- Text from records, notebook pages and literature is data; the AI's tools
  are the person's own permissions; records change only by proposal.
- Conversations are kept for the person (History), deletable, and expire
  after 90 days unless kept. They are not in the lab's backups by default.
- Every AI action on a record is in its history as "via AI · <provider>".

## 10. Building it

### Where the code goes

| Piece | Where |
| --- | --- |
| Providers and adapters (CLI drivers, Anthropic, OpenAI-compatible, local) | `app/ai/providers.py` |
| The tool loop for API and local models | `app/ai/agent.py`, over `app/assistant_tools.py` |
| The live feed | `app/ai/feed.py` |
| Memory and profile | `app/ai/memory.py`, `my_patterns` in `app/assistant_compute.py` |
| Splitting work | `app/work_split.py`, `schedule_work` tool |
| Routes (`/api/ai/...`, Settings → AI, the Planner page) | `app/ai/routes.py` |
| Panel, button, highlights, notebook co-writer | `frontend/src/ai/` (built with the notebook bundle) |

### Database (one Alembic revision after the newest, `migrations/helpers.py`)

`ai_conversations` (owner, provider, title, created, kept, expires),
`ai_messages` (conversation, order, role, content, tool calls, tokens),
`ai_memories` (owner, text, kind, source conversation, created),
`ai_provider_settings` (owner, kind, base URL, model, encrypted key),
`ai_profile` (owner, fields JSON). `proposals.source` gains the conversation.
`scripts/upgrade-check.py` with SQLite and `--postgres`.

### Tests

- Each adapter against a recorded stream (tool calls, streaming, errors);
  each CLI driver against a recorded event file; a real run per provider
  before release.
  - 3.0.0 (December 2026), as run: Claude Code, Codex and Qwen Code (on
    Qwen4-35B-A3B behind vLLM); a model on the lab network (the same Qwen4,
    with its key); the Anthropic-format adapter against that Qwen4's
    Anthropic-compatible endpoint. Each run: ask about a cage, log two
    weights, see the proposal card, approve, open History.
  - 3.0.1, as run: Gemini CLI 0.73, with its own settings and stream, on
    the same Qwen4 through a test-only translator from the Gemini API to
    vLLM (Google no longer serves a personal Google sign-in, and no Gemini
    key was at hand). It found two faults that left Gemini without
    BioManager's tools in 3.0.0; fixed in 3.0.1. Not yet run on Google's
    own models with a Gemini API key.
  - Not run for real: each hosted provider against its own address with a real key
    (Anthropic, OpenAI, Gemini, xAI, OpenRouter, DeepSeek, Qwen, Kimi, GLM,
    Doubao, MiniMax). Their adapters and key storage ran for real as above;
    run one question with a real key before calling a provider checked.
- The in-app agent can do nothing a Propose-only token can't.
- Feed events name the right `data-ref`s; highlights appear and clear.
- Notebook writing: one Undo removes a whole turn; signed pages refused;
  the lab switch makes it a proposal.
- `schedule_work`: fixed days never move, windows respected, no day over its
  limit, unfit tasks reported.
- Memories: never written without a click; forget removes them from the next
  conversation.
- Local endpoint refused unless private.

### Docs (same piece of work)

New guide pages (English and Chinese): **The AI panel** (choosing a model,
the button, approving in the panel, the notebook, memory and privacy) and
**Plan a mouse experiment**. Updated: AI assistants, Connect an AI assistant,
Notebook, Calendar, Experiments, Lab setup, Settings; README; the site's
front page (a feature card); `docs/DEVELOPMENT.md`; `llms.txt`.

## Order of work

Each step is releasable on its own.

1. **ADR and settings**: Settings → AI, provider detection (local, API keys,
   the four CLIs), Lab setup → AI. (3.0 beta)
2. **The panel, read-only**: button, panel, page context, status card,
   answers to questions, live *reading* highlights.
3. **Proposals in the panel**: cards, approve in place, reply to revise,
   ghosts for *will change* and on the calendar. (3.0)
4. **The notebook co-writer**: direct writing, AI marks, one-step undo.
5. **The Planner and Plan an experiment**, the guide page, whole-calendar
   updates.
6. **Work split into days**: `schedule_work`, noticing to-dos, overloaded
   days.
7. **Profile and memory**.
8. **Phones**: bottom sheet on the web app; iOS and Android after.

## Decided (2026-12-10)

- The AI panel and its proposal cards are on the right; the Planner for
  long sessions.
- API keys on a lab server are kept on the server, encrypted (§1b).
- Driving a person's own CLI on their own subscription needs no extra terms
  check (§1a).

## Open questions

- Which providers to preset first for labs in China; whether to offer a
  lab-shared local model in the server bundle (`deploy/`).
- Whether noticing to-dos in the notebook is wanted, or too much.
