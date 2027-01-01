# biofamily-ai

The AI shared by BioManager and BioAnalyst: the models, the person's own
CLIs, and what the browser draws of an answer. Why it is one package, and
why it lives in BioManager's repository: `docs/adr/0017`.

## Python (`biofamily_ai`, standard library only)

| Module | What it is |
| --- | --- |
| `providers` | `OpenAIProvider`, `LocalProvider`, `AnthropicProvider`, `ScriptedProvider`: `stream(messages, tools)` yields `text`, `tool_call` and `usage` events; `ProviderError` has words for the person |
| `cli` | `CliProvider(name, model, mcp_url, token, stopping, effort, home, web)` for `claude_code`, `codex`, `gemini_cli`, `qwen_code`: the CLI runs with only the app's tools, over MCP, and its events come back as `text`, `tool_call`, `tool_result`, `usage`; `status`, `find`, `signed_in` |
| `addresses` | `check_local(url)` (a model in the lab stays there), `private(host)`, `RemoteRefused` |
| `host` | `configure(name=, server=, token_env=, settings=, gettext=, allow_loopback=, turn_timeout_s=, tool_timeout_s=)` |

An app puts `packages/biofamily-ai` on `sys.path` and calls
`biofamily_ai.host.configure(...)` once as it starts (BioManager:
`app/__init__.py`).

## Browser (`biofamily_ai/ui`, served by the app)

| File | Global | What it draws |
| --- | --- | --- |
| `ai-text.js` | `BioAiText.rich(text, esc)` | a reply as paragraphs, lists, headings and tables |
| `ai-blocks.js` | `BioAiBlocks.render(block, ctx)` | a table, a record's card, numbers, a checklist, bars, a plate, a timeline under a step |
| `ai-attach.js` | `BioAiAttach.tray`, `.dropZone`, `.preview`, `.photo` | the photos and files going with a message |
| `ai-proposal.js` | `BioAiProposal.render(card, ev, ctx)`, `.supersede` | a change waiting for the person's approval |
| `ai-cell.js` | `BioCell` | 元胞, the cell that shows the AI is there and thinking |

Each takes the app's `t` (translation) and `esc` (HTML escape) rather than
having its own. The styles are each app's: the class names these draw
(`ai-proposal`, `ai-changes`, `ai-card-actions`, `ai-attach-*`, `ai-block-*`,
`ai-lightbox`, `ai-table`, `ai-num`) are part of the interface.

## Changes that reach BioAnalyst

BioAnalyst pins this repository as a submodule, so a change here reaches it
when it moves the pin. Note here a change to what the package offers:

- 1.0.0: first as a package (from BioManager 3.7's `ai_providers.py`,
  `ai_cli.py` and `static/ai-*.js`). New: `host`, `addresses`,
  `ai-text.js`, `ai-attach.js`, `ai-proposal.js`; `CliProvider(web=True)`
  (Claude Code's own WebSearch and WebFetch besides the app's tools), and
  `host.tool_timeout_s` and `host.turn_timeout_s` for an app whose tools
  take long (an analysis).
