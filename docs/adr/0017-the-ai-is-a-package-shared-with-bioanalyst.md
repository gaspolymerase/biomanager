# The AI is a package shared with BioAnalyst, kept in this repository

BioAnalyst, the lab's analysis app, has an AI window of its own that does
what the AI panel does: it talks to a model in the lab or to the person's own
Claude Code or Codex, draws what a step found, takes photos and files with a
message, and waits for the person's approval before a change. It had its own
copy of each of these, and each copy fell behind the other: BioAnalyst's
Claude Code and Codex read their tools from a JSON reply, where BioManager's
call them over MCP, and its window had no blocks, no proposal cards and no
attachments.

The parts both apps need are one package, **biofamily-ai**, in
`packages/biofamily-ai`:

- `biofamily_ai.providers`: the model as one stream of events (an
  OpenAI-compatible server, a model in the lab, Anthropic). Standard library
  only; no redirects.
- `biofamily_ai.cli`: the person's own Claude Code, Codex, Gemini CLI or
  Qwen Code, headless, with no tools of their own, only the app's over MCP.
- `biofamily_ai.addresses`: whether a model is on this computer or the
  lab's network.
- `biofamily_ai.host`: what the app tells the package about itself, once
  (its name, its MCP server's name, its translation, whether a model on
  this computer's own loopback may be called).
- `biofamily_ai/ui`: the browser's side (a reply's text, blocks, the files
  going with a message, a proposal's card, the cell).

What stays each app's own: which providers a lab may use and where a key
may go (`ai_settings`), the conversation and its feed, the panel or window
around the shared parts, and the styles (each app draws the shared class
names with its own design tokens).

It lives here rather than in a repository of its own because BioManager is
where it is used most and tested most: a change to it runs BioManager's
whole suite in the same pull request. BioAnalyst pins this repository as a
git submodule (`vendor/biomanager`) at one commit, so a change here reaches
BioAnalyst only when it moves the pin, after its own tests and evaluation.
It is not published to PyPI or npm.

The package takes nothing from `app/`: no Flask, no database, no
`gettext` of BioManager's. A test that imported `app` from it would be the
first sign it was becoming BioManager's again.

## Consequences

- `app/ai_providers.py` keeps only `for_settings`; `app/ai_cli.py` is gone
  (`from biofamily_ai import cli as ai_cli`). Tests that replace how a call
  goes out patch the package's module (`biofamily_ai.providers._open`).
- `app/__init__.py` puts the package on `sys.path`, so the Dockerfile
  copies `packages/` and `Biomanager.spec` bundles it (its `ui` folder as
  data). Nothing is installed with pip.
- Words in the package are English; BioManager's translations still cover
  them (`tests/test_i18n.py` reads the package's `gettext` and `t()` calls).
- A change to the package's interface (a function's arguments, a class name
  the UI draws) breaks BioAnalyst only when it next moves its pin: note such
  a change in the package's README.
