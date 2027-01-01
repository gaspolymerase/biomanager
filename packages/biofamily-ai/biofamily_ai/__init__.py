"""biofamily-ai: the AI shared by BioManager and BioAnalyst.

    providers   the model as one stream of events (OpenAI-compatible servers,
                a model in the lab, Anthropic), standard library only
    cli         the person's own Claude Code, Codex, Gemini CLI or Qwen Code,
                with only the app's tools, over MCP
    addresses   whether a model is on this computer or the lab's network
    host        what the app tells the package about itself (configure)
    ui/         the browser side: ai-blocks.js (tables, cards, charts under a
                step), ai-text.js (a reply as paragraphs, lists and tables),
                ai-attach.js (photos and files going with a message),
                ai-proposal.js (a change waiting for the person's approval),
                ai-cell.js (the cell that shows the AI is there); each app
                styles them with its own design tokens

It lives in BioManager's repository (packages/biofamily-ai); BioAnalyst pins
that repository as a git submodule. docs/adr/0017 says why.
"""
from pathlib import Path

__version__ = "1.0.0"

# The browser's files, for an app to serve (BioManager: /static/ai/<file>).
UI_DIR = Path(__file__).resolve().parent / "ui"
