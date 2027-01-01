"""The AI answered by a person's own CLI, on their own subscription: Claude
Code, Codex, Gemini CLI or Qwen Code, run on this computer under the CLI's
own sign-in. The app never sees a token of theirs.

Run only on the person's own computer, where their CLI is installed and
signed in (in BioManager: the desktop app's own window, or the desktop for a
lab server its window shows, app/ai_relay.py). One computer may hold several
accounts of a CLI, each signed in in a folder of its own (`home`:
CLAUDE_CONFIG_DIR, CODEX_HOME).

Each turn starts the CLI headless, in an empty folder of its own, with:
  - no tools of its own (no shell, no files): only the app's, over MCP
    (BioManager: /api/v1/mcp with the turn's Propose-only token; BioAnalyst:
    a server of its own for the run), named host.server in the CLI's config;
  - the panel's instructions, and the conversation so far as a transcript;
  - the person's words on stdin.
and reads its streamed JSON events, each driver turning its CLI's events
into the same few the agent knows (ai_agent._cli_turn):
    {"type": "text", "delta"}                   the reply as it is written
    {"type": "tool_call", "id", "name", "arguments"}   a tool it calls (the app's name)
    {"type": "tool_result", "id", "ok", "content"}     what the tool answered (text)
    {"type": "usage", "input", "output"}
and raises ProviderError with words for the person when it can't.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import host
from .providers import ProviderError

# Where people's CLIs are installed: a desktop app opened from the Finder
# doesn't get the shell's PATH.
EXTRA_PATH = ("~/.local/bin", "~/.claude/local", "/opt/homebrew/bin", "/usr/local/bin", "~/.npm-global/bin",
              "~/.bun/bin", "~/.volta/bin", "~/Library/pnpm", "~/.cargo/bin", "/usr/bin")


def _cli(label, binary, provider, region, install, sign_in):
    return {"label": label, "binary": binary, "provider": provider, "region": region, "install": install,
            "sign_in": sign_in}


CLIS = {
    "claude_code": _cli("Claude Code", "claude", "Anthropic", "US", "npm install -g @anthropic-ai/claude-code",
                        "claude, then /login"),
    "codex": _cli("Codex", "codex", "OpenAI", "US", "npm install -g @openai/codex", "codex login"),
    "gemini_cli": _cli("Gemini CLI", "gemini", "Google", "US", "npm install -g @google/gemini-cli",
                       "gemini, with a Gemini API key or a Google Cloud project"),
    "qwen_code": _cli("Qwen Code", "qwen", "Alibaba (Qwen)", "China", "npm install -g @qwen-code/qwen-code",
                      "qwen, then sign in with Qwen"),
}


def is_cli(provider: str) -> bool:
    return provider in CLIS


# ---------------------------------------------------------------- finding them

def _search_path() -> str:
    extra = [str(Path(p).expanduser()) for p in EXTRA_PATH]
    nvm = Path("~/.nvm/versions/node").expanduser()
    if nvm.is_dir():
        extra += [str(d / "bin") for d in sorted(nvm.iterdir(), reverse=True)]
    return os.pathsep.join([os.environ.get("PATH", ""), *extra])


def find(name: str) -> str:
    """The CLI's path on this computer, or ""."""
    info = CLIS.get(name)
    return (shutil.which(info["binary"], path=_search_path()) or "") if info else ""


_status_cache: dict[tuple[str, str], tuple[float, dict]] = {}
HOME_VARS = {"claude_code": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME"}


def home_env(name: str, home: str = "") -> dict:
    """The environment that points the CLI at an account's own folder."""
    var = HOME_VARS.get(name)
    return {var: home} if var and home else {}


def status(name: str, home: str = "") -> dict:
    """Whether the CLI is on this computer, its version, and whether the
    account (its own folder `home`, or the usual one) is signed in; kept a minute."""
    hit = _status_cache.get((name, home))
    if hit and time.monotonic() - hit[0] < 60:
        return hit[1]
    path = find(name)
    out = {"installed": bool(path), "version": "", "signed_in": None}
    if path:
        said = _quiet([path, "--version"])
        out["version"] = said[1].strip().splitlines()[0][:80] if said and said[1].strip() else ""
        out["signed_in"] = signed_in(name, path, home)
    _status_cache[(name, home)] = (time.monotonic(), out)
    return out


def _quiet(args: list[str], env: dict | None = None) -> tuple[int, str] | None:
    """(exit code, what it printed) of a short command that spends no quota."""
    try:
        done = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
                              stdin=subprocess.DEVNULL,
                              env={**os.environ, "PATH": _search_path(), **(env or {})})
    except (OSError, subprocess.SubprocessError):
        return None
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def _auth_type(settings: str) -> str:
    try:
        data = json.loads(Path(settings).expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    auth = ((data.get("security") or {}).get("auth") or {}) if isinstance(data, dict) else {}
    return str(auth.get("selectedType") or "")


def signed_in(name: str, path: str, home: str = "") -> bool | None:
    """Whether the CLI says it is signed in, without spending quota; None
    when it can't tell. Only yes or no is kept: never whose account."""
    if name == "claude_code":
        said = _quiet([path, "auth", "status"], home_env(name, home))
        if said is None:
            return None
        try:
            return bool(json.loads(said[1]).get("loggedIn"))
        except (ValueError, AttributeError):
            return said[0] == 0
    if name == "codex":
        said = _quiet([path, "login", "status"], home_env(name, home))
        return None if said is None else said[0] == 0
    if name == "gemini_cli":
        return True if (_auth_type("~/.gemini/settings.json") or os.environ.get("GEMINI_API_KEY")) else None
    if name == "qwen_code":
        return True if _auth_type("~/.qwen/settings.json") else None
    return None


# ---------------------------------------------------------------- the conversation, as text

def transcript(messages: list[dict]) -> str:
    """Earlier turns for a CLI that starts afresh each turn: what was said,
    and which tools were used (their answers can be read again)."""
    lines = []
    for m in messages:
        role = m.get("role")
        if role == "user" and m.get("content"):
            lines.append(f"Person: {m['content']}")
        elif role == "assistant":
            used = [c.get("function", {}).get("name", "") for c in m.get("tool_calls") or []]
            if used:
                lines.append("(You used: " + ", ".join(u for u in used if u) + ")")
            if m.get("content"):
                lines.append(f"You: {m['content']}")
    return "\n".join(lines)


def prompt_for(messages: list[dict]) -> str:
    """The person's last words, after the conversation before them."""
    users = [i for i, m in enumerate(messages) if m.get("role") == "user"]
    if not users:
        return ""
    last = users[-1]
    earlier = transcript([m for m in messages[:last] if m.get("role") != "system"])
    words = messages[last].get("content") or ""
    return (f"The conversation so far:\n{earlier}\n\nThe person now says:\n{words}" if earlier else words)


# ---------------------------------------------------------------- running one

# What Google says when Gemini CLI is signed in with a personal Google account,
# which it no longer serves (it asks for an API key or a Cloud project).
GEMINI_PERSONAL_ENDED = "no longer supported for gemini code assist for individuals"


def _stopped(name: str, label: str, code, stderr: str) -> str:
    """Why a CLI stopped, in one line: its own error line, not the warnings
    it prints before it."""
    if name == "gemini_cli" and GEMINI_PERSONAL_ENDED in stderr.lower():
        return ("Gemini CLI can't answer with a personal Google sign-in: Google no longer allows it. Run gemini "
                "in a terminal and choose a Gemini API key or Vertex AI (a Google Cloud project), or choose "
                f"another model in {host.settings}.")
    lines = [ln.strip() for ln in stderr.splitlines() if ln.strip()]
    said = next((ln for ln in lines if "error" in ln.lower() and not ln.lower().startswith("warning")),
                lines[-1] if lines else "")
    return f"{label} stopped (exit {code})" + (f": {said[:300]}" if said else ".")


class _Run:
    """The CLI's process for one turn: its lines as they come, stopped when
    the person presses Stop (`stopping`) or the turn takes too long."""

    def __init__(self, args: list[str], stdin: str, cwd: str, env: dict, stopping=None):
        self.args, self.stdin, self.cwd, self.env, self.stopping = args, stdin, cwd, env, stopping
        self.proc = None
        self.stopped = False
        self.stderr = ""

    def lines(self):
        try:
            self.proc = subprocess.Popen(self.args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, cwd=self.cwd, env=self.env, text=True, bufsize=1,
                                         encoding="utf-8", errors="replace",
                                         start_new_session=True)    # its own group, stopped whole
        except OSError as e:
            raise ProviderError(f"Can't start {self.args[0]}: {e}") from None
        threading.Thread(target=self._feed, daemon=True).start()
        reading_err = threading.Thread(target=self._read_err, daemon=True)
        reading_err.start()
        threading.Thread(target=self._watch, daemon=True).start()
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except ValueError:
                continue
        self.proc.wait()
        reading_err.join(timeout=5)     # a CLI that fails at once: its reason, not an empty line

    def _feed(self):
        try:
            self.proc.stdin.write(self.stdin)
            self.proc.stdin.close()
        except OSError:
            pass

    def _read_err(self):
        try:
            self.stderr = self.proc.stderr.read()[-4000:]
        except (OSError, ValueError):
            pass

    def _watch(self):
        started = time.monotonic()
        while self.proc.poll() is None:
            if (self.stopping and self.stopping()) or time.monotonic() - started > host.turn_timeout_s:
                self.stopped = True
                self._signal(signal.SIGTERM)
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self._signal(signal.SIGKILL)
                return
            time.sleep(0.4)

    def finish(self) -> None:
        """The answer is complete: a CLI still running (Qwen Code tidying up)
        is ended, without counting as a failure."""
        if self.proc is not None and self.proc.poll() is None:
            self.stopped = True
            self._signal(signal.SIGTERM)
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._signal(signal.SIGKILL)

    def _signal(self, sig) -> None:
        """The CLI and whatever it started (a child holding its output open
        would keep the turn waiting)."""
        try:
            os.killpg(self.proc.pid, sig)
        except (OSError, AttributeError):
            try:
                self.proc.send_signal(sig)
            except OSError:
                pass

    @property
    def failed(self) -> bool:
        return bool(self.proc and self.proc.returncode not in (0, None) and not self.stopped)


def _tool_name(name: str) -> str:
    """The app's own name for a tool, whatever prefix the CLI puts on it."""
    SERVER = host.server
    for prefix in (f"mcp__{SERVER}__", f"mcp_{SERVER}_", f"{SERVER}__", f"{SERVER}.", f"{SERVER}/"):
        if name.startswith(prefix):
            return name[len(prefix):]
    return name


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(c.get("text", "") for c in content if isinstance(c, dict))
    return json.dumps(content, ensure_ascii=False, default=str) if content is not None else ""


# ---------------------------------------------------------------- each CLI's events

def claude_events(events, label: str = "Claude Code"):
    """Claude Code's --output-format stream-json (with --verbose and
    --include-partial-messages)."""
    partial = False
    for ev in events:
        kind = ev.get("type")
        if kind == "stream_event":
            inner = ev.get("event") or {}
            delta = inner.get("delta") or {}
            if inner.get("type") == "content_block_delta" and delta.get("type") == "text_delta" and delta.get("text"):
                partial = True
                yield {"type": "text", "delta": delta["text"]}
        elif kind == "assistant":
            for block in (ev.get("message") or {}).get("content") or []:
                if block.get("type") == "text" and block.get("text") and not partial:
                    yield {"type": "text", "delta": block["text"]}
                elif block.get("type") == "tool_use":
                    yield {"type": "tool_call", "id": block.get("id", ""), "name": _tool_name(block.get("name", "")),
                           "arguments": block.get("input") if isinstance(block.get("input"), dict) else {}}
            partial = False
        elif kind == "user":
            for block in (ev.get("message") or {}).get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    yield {"type": "tool_result", "id": block.get("tool_use_id", ""), "ok": not block.get("is_error"),
                           "content": _text_of(block.get("content"))}
        elif kind == "result":
            u = ev.get("usage") or {}
            yield {"type": "usage", "input": (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0)
                   + (u.get("cache_creation_input_tokens") or 0), "output": u.get("output_tokens") or 0}
            if ev.get("is_error"):
                raise ProviderError(_claude_error(ev, label))
            return      # the answer is complete (Qwen Code may go on running a while)


def _claude_error(ev: dict, label: str = "Claude Code") -> str:
    said = str(ev.get("result") or (ev.get("error") or {}).get("message") or ev.get("subtype") or "error")
    if "login" in said.lower() or "auth" in said.lower() or "api key" in said.lower():
        return f"{label} isn't signed in on this computer ({said[:200]}). Run it in a terminal and sign in."
    return f"{label} stopped: {said[:300]}"


def qwen_events(events):
    """Qwen Code's stream-json: Claude Code's format. Qwen Code 0.30 reaches
    MCP tools through two of its own, tool_search (which loads them: not a
    step) and tool_call (which calls one by name), and gives each answer
    twice, compact then spaced: the panel sees the app's tool and the
    answer once (a proposal's card needs both)."""
    searches: set[str] = set()
    for ev in claude_events(events, "Qwen Code"):
        if ev["type"] == "tool_call" and ev["name"] == "tool_search":
            searches.add(ev["id"])
            continue
        if ev["type"] == "tool_call" and ev["name"] == "tool_call" and isinstance(ev["arguments"].get("name"), str):
            args = ev["arguments"].get("arguments")
            ev = {**ev, "name": _tool_name(ev["arguments"]["name"]), "arguments": args if isinstance(args, dict) else {}}
        elif ev["type"] == "tool_result":
            if ev["id"] in searches:
                continue
            ev = {**ev, "content": _once(ev["content"])}
        yield ev


def _once(content: str) -> str:
    """A JSON answer given twice ("{…}\\n{…}"), once."""
    try:
        json.loads(content)
        return content
    except ValueError:
        pass
    try:
        first, end = json.JSONDecoder().raw_decode(content)
        rest = content[end:].strip()
        if rest and json.loads(rest) == first:
            return content[:end]
    except ValueError:
        pass
    return content


def codex_events(events):
    """Codex's exec --json: whole items, no text as it is written."""
    started: set[str] = set()
    for ev in events:
        kind = ev.get("type")
        item = ev.get("item") or {}
        if kind in ("item.started", "item.completed") and item.get("type") == "mcp_tool_call":
            iid = str(item.get("id") or "")
            call = {"type": "tool_call", "id": iid, "name": _tool_name(str(item.get("tool") or "")),
                    "arguments": item.get("arguments") if isinstance(item.get("arguments"), dict) else {}}
            if iid not in started:
                started.add(iid)
                yield call
            if kind == "item.completed":
                err = item.get("error") or {}
                res = item.get("result") or {}
                content = _text_of(res.get("content")) if isinstance(res, dict) else ""
                ok = item.get("status") == "completed" and not err
                yield {"type": "tool_result", "id": iid, "ok": ok,
                       "content": content if ok or content else str(err.get("message") or "failed")}
        elif kind == "item.completed" and item.get("type") == "agent_message" and item.get("text"):
            yield {"type": "text", "delta": item["text"] + "\n\n"}
        elif kind == "turn.completed":
            u = ev.get("usage") or {}
            yield {"type": "usage", "input": u.get("input_tokens") or 0, "output": u.get("output_tokens") or 0}
            return
        elif kind in ("turn.failed", "error"):
            message = str((ev.get("error") or {}).get("message") or ev.get("message") or "error")
            if "login" in message.lower() or "auth" in message.lower() or "401" in message:
                raise ProviderError(f"Codex isn't signed in on this computer ({message[:200]}). Run codex login.")
            raise ProviderError(f"Codex stopped: {message[:300]}")


def gemini_events(events):
    """Gemini CLI's --output-format stream-json."""
    for ev in events:
        kind = ev.get("type")
        if kind == "message" and ev.get("role") == "assistant" and ev.get("content"):
            yield {"type": "text", "delta": str(ev["content"])}
        elif kind == "tool_use":
            yield {"type": "tool_call", "id": str(ev.get("tool_id") or ""), "name": _tool_name(str(ev.get("tool_name") or "")),
                   "arguments": ev.get("parameters") if isinstance(ev.get("parameters"), dict) else {}}
        elif kind == "tool_result":
            ok = ev.get("status") == "success"
            content = ev.get("output") if isinstance(ev.get("output"), str) else \
                str((ev.get("error") or {}).get("message") or "")
            yield {"type": "tool_result", "id": str(ev.get("tool_id") or ""), "ok": ok, "content": content or ""}
        elif kind == "result":
            st = ev.get("stats") or {}
            yield {"type": "usage", "input": st.get("input_tokens") or 0, "output": st.get("output_tokens") or 0}
            if ev.get("status") == "error":
                message = str((ev.get("error") or {}).get("message") or "error")
                if "auth" in message.lower() or "login" in message.lower() or "credential" in message.lower():
                    raise ProviderError(f"Gemini CLI isn't signed in on this computer ({message[:200]}). Run gemini "
                                        "in a terminal and sign in.")
                raise ProviderError(f"Gemini CLI stopped: {message[:300]}")
            return


DRIVERS = {"claude_code": claude_events, "codex": codex_events, "gemini_cli": gemini_events,
           "qwen_code": qwen_events}


# ---------------------------------------------------------------- the command line

def _claude_command(path: str, folder: Path, mcp_url: str, token: str, system: str, model: str,
                    web: bool = False) -> list[str]:
    SERVER = host.server
    config = _private_file(folder / "mcp.json", json.dumps({"mcpServers": {SERVER: {
        "type": "http", "url": mcp_url, "headers": {"Authorization": f"Bearer {token}"}}}}))
    # web: the CLI's own web lookups, WebSearch and WebFetch, and nothing else of its own
    own, allowed = ("WebSearch,WebFetch", f"mcp__{SERVER},WebSearch,WebFetch") if web else ("", f"mcp__{SERVER}")
    args = [path, "-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
            "--mcp-config", str(config), "--strict-mcp-config", "--tools", own,
            "--allowedTools", allowed, "--permission-mode", "dontAsk",
            "--setting-sources", "project", "--no-session-persistence", "--system-prompt", system]
    if model:
        args += ["--model", model]
    return args


def _private_file(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    path.chmod(0o600)
    return path


def _codex_command(path: str, folder: Path, mcp_url: str, _token: str, _system: str, model: str) -> list[str]:
    # The token goes in the environment (host.token_env, BIOMANAGER_MCP_TOKEN
    # in BioManager), as Codex takes it: never on the command line.
    SERVER = host.server
    args = [path, "exec", "--json", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config",
            "-s", "read-only", "-C", str(folder),
            "-c", 'approval_policy="never"', "-c", "features.shell_tool=false", "-c", 'web_search="disabled"',
            "-c", f'mcp_servers.{SERVER}.url="{mcp_url}"',
            "-c", f'mcp_servers.{SERVER}.bearer_token_env_var="{host.token_env}"',
            "-c", f'mcp_servers.{SERVER}.default_tools_approval_mode="approve"',
            "-c", f"mcp_servers.{SERVER}.required=true"]
    if host.tool_timeout_s:
        args += ["-c", f"mcp_servers.{SERVER}.tool_timeout_sec={int(host.tool_timeout_s)}"]
    model = model or _codex_own_model()
    if model:
        args += ["-m", model]
    return args + ["-"]


def _codex_own_model(home: str = "") -> str:
    """The model the person chose in Codex itself (`model` in its
    config.toml). --ignore-user-config leaves out their servers and tools, but
    also this choice, and Codex's own default may not be one their account can
    use (a ChatGPT account can't use every model), so it is passed again."""
    import tomllib
    folder = Path(home or os.environ.get("CODEX_HOME") or "~/.codex").expanduser()
    try:
        with open(folder / "config.toml", "rb") as f:
            model = tomllib.load(f).get("model")
    except (OSError, ValueError):
        return ""
    return model.strip()[:120] if isinstance(model, str) else ""


def _gemini_command(path: str, folder: Path, mcp_url: str, token: str, _system: str, model: str) -> list[str]:
    # The settings of this turn's own folder (its workspace, trusted for this
    # run by GEMINI_CLI_TRUST_WORKSPACE, see ENVIRONMENT): the app's
    # server, trusted, and its tools as the only ones. Gemini CLI ignores a
    # system settings file outside a folder root owns, so
    # GEMINI_CLI_SYSTEM_SETTINGS_PATH no longer works for this. Its core tools
    # are an allowlist that denies every other tool, MCP ones included: an
    # empty list would leave it none.
    SERVER = host.server
    (folder / ".gemini").mkdir(mode=0o700, exist_ok=True)
    _private_file(folder / ".gemini" / "settings.json", json.dumps({
        "mcpServers": {SERVER: {"httpUrl": mcp_url, "headers": {"Authorization": f"Bearer {token}"},
                                "trust": True, "timeout": 600000}},
        "mcp": {"allowed": [SERVER]}, "tools": {"core": [f"mcp_{SERVER}_*"]}}))
    args = [path, "--output-format", "stream-json", "--skip-trust", "--allowed-mcp-server-names", SERVER,
            "-e", "none"]
    if model:
        args += ["-m", model]
    return args


def _qwen_command(path: str, folder: Path, mcp_url: str, token: str, _system: str, model: str) -> list[str]:
    SERVER = host.server
    config = _private_file(folder / "mcp.json", json.dumps({"mcpServers": {SERVER: {
        "httpUrl": mcp_url, "headers": {"Authorization": f"Bearer {token}"}, "trust": True,
        "discoveryTimeoutMs": 15000, "timeout": 600000}}}))
    args = [path, "--output-format", "stream-json", "--include-partial-messages", "--mcp-config", str(config),
            "--allowed-mcp-server-names", SERVER, "--approval-mode", "default",
            "--allowed-tools", f"mcp__{SERVER}", "--core-tools", f"mcp__{SERVER}"]
    if model:
        args += ["-m", model]
    return args


COMMANDS = {"claude_code": _claude_command, "codex": _codex_command, "gemini_cli": _gemini_command,
            "qwen_code": _qwen_command}
def with_effort(name: str, args: list[str], effort: str) -> list[str]:
    """How hard it thinks, as the CLI takes it: Claude Code's --effort, Codex's
    model_reasoning_effort (before the "-" that reads the words from stdin)."""
    if not effort:
        return args
    if name == "claude_code":
        return args + ["--effort", effort]
    if name == "codex":
        at = len(args) - 1 if args and args[-1] == "-" else len(args)
        return args[:at] + ["-c", f'model_reasoning_effort="{effort}"'] + args[at:]
    return args


# What each needs in its environment besides. Gemini CLI loads its settings
# before it reads --skip-trust, so without this the turn folder's own (and
# with them the app's server, and no built-in tools) would be ignored.
ENVIRONMENT = {"gemini_cli": {"GEMINI_CLI_TRUST_WORKSPACE": "true"}}
# Those that take the panel's instructions as a system prompt; the others get
# them at the top of what they read.
OWN_SYSTEM_PROMPT = {"claude_code"}


class CliProvider:
    """One CLI for one turn. stream() runs it and yields the driver's events."""

    def __init__(self, name: str, model: str = "", mcp_url: str = "", token: str = "", stopping=None,
                 effort: str = "", home: str = "", web: bool = False):
        self.name, self.model, self.mcp_url, self.token, self.stopping = name, model, mcp_url, token, stopping
        self.effort = effort
        self.web = web and name == "claude_code"    # Claude Code's own WebSearch and WebFetch, besides the app's tools
        self.home = home            # the account's own folder (app/ai_accounts.py), or "" for the usual one
        self.info = CLIS[name]

    def stream(self, messages: list[dict], _tools=None):
        path = find(self.name)
        if not path:
            raise ProviderError(f"{self.info['label']} isn't installed on this computer. Install it "
                                f"({self.info['install']}), sign in ({self.info['sign_in']}), and ask again.")
        system = next((m.get("content") or "" for m in messages if m.get("role") == "system"), "")
        words = prompt_for(messages)
        if self.name not in OWN_SYSTEM_PROMPT and system:
            words = f"{system}\n\n---\n\n{words}"
        with tempfile.TemporaryDirectory(prefix=f"{host.server}-ai-") as tmp:
            folder = Path(tmp)
            model = self.model or (_codex_own_model(self.home) if self.name == "codex" and self.home else "")
            extra = {"web": True} if self.web else {}
            args = with_effort(self.name, COMMANDS[self.name](path, folder, self.mcp_url, self.token, system, model,
                                                              **extra), self.effort)
            env = {**os.environ, "PATH": _search_path(), host.token_env: self.token,
                   **ENVIRONMENT.get(self.name, {}), **home_env(self.name, self.home),
                   **({"MCP_TOOL_TIMEOUT": str(int(host.tool_timeout_s * 1000))}
                      if host.tool_timeout_s and self.name == "claude_code" else {})}
            run = _Run(args, words, str(folder), env, self.stopping)
            try:
                yield from DRIVERS[self.name](run.lines())
            finally:
                run.finish()
            if run.failed:
                raise ProviderError(_stopped(self.name, self.info["label"], run.proc.returncode, run.stderr))
