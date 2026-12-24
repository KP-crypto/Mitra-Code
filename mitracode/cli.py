import asyncio
import json
from . import __version__, tools
import sys
from pathlib import Path

import typer
from prompt_toolkit import prompt
from prompt_toolkit.history import InMemoryHistory
from .menu import HELP, MODES, choose, menu_app
from rich.console import Console

from .agent import run, terminal
from .custom_agents import discover_agents, find_agent, format_agents
from .providers import HOME, configure, vault
from .session import Sessions
from .workspace import clean, snapshot

app = typer.Typer(help="MitraCode • interactive coding assistant")
console = Console()
def show(value):
    console.print(clean(value), markup=False, highlight=False)


def confirm(message):
    if not sys.stdin.isatty():
        return False
    show(message)
    return prompt("Type yes to approve > ") == "yes"


def registry():
    if HOME.is_symlink():
        raise PermissionError("Unsafe settings directory")
    HOME.mkdir(mode=0o700, exist_ok=True)
    HOME.chmod(0o700)
    return Sessions(HOME, Path.cwd())


def known_session(db, session_id):
    try:
        db.check(session_id)
    except ValueError:
        typer.echo(f"Unknown session '{session_id}' for this workspace. "
                   "Run 'mitracode sessions' to list session IDs.", err=True)
        raise typer.Exit(1)


def handle_mcp(arg, approve, show, custom_agent=None):
    """ /mcp lists discovered tools; /mcp ALIAS lists one server; manual call kept. """
    alias, _, rest = arg.strip().partition(" ")
    tool, _, payload = rest.strip().partition(" ")
    if alias == "refresh":
        if not tools.mcp_config():
            show(tools.format_mcp_tools({}))
            return
        show(tools.format_mcp_tools(tools.discover_mcp(approve, refresh=True)))
        return
    if not alias:
        if not tools.mcp_config():
            show(tools.format_mcp_tools({}))
            return
        show(tools.format_mcp_tools(tools.discover_mcp(approve)))
        return
    if alias not in tools.mcp_config():
        show(f"Unknown MCP server '{alias}'. Run /mcp to list configured servers.")
        return
    if not tool:
        show(tools.format_mcp_tools(tools.discover_mcp(approve, [alias])))
        return
    try:
        params = json.loads(payload or "{}")
    except json.JSONDecodeError:
        show("MCP arguments must be valid JSON, for example /mcp docs lookup {\"query\":\"x\"}")
        return
    if not isinstance(params, dict):
        show("MCP arguments must be a JSON object.")
        return
    async def invoke():
        return await asyncio.wait_for(
            tools.mcp_call(alias, tool, params, approve, custom_agent=custom_agent), 120)
    show(asyncio.run(invoke()))


@app.command()
def sessions():
    """Show session IDs for this directory."""
    for row in registry().list():
        show("  ".join(row))


@app.command()
def history(session_id: str):
    db = registry()
    known_session(db, session_id)
    for row in db.history(session_id):
        show("  ".join(row))


@app.command()
def export(session_id: str):
    """Write sanitized history to stdout as JSON."""
    db = registry()
    known_session(db, session_id)
    print(json.dumps(db.history(session_id)))


@app.command()
def delete(session_id: str):
    db = registry()
    known_session(db, session_id)
    if not sys.stdin.isatty():
        typer.echo("Nothing deleted: 'mitracode delete' needs an interactive "
                   "terminal so you can confirm. Run it directly in a terminal.", err=True)
        raise typer.Exit(1)
    if confirm(f"Permanently erase session {session_id}? Audit records remain."):
        db.delete(session_id)
        show(f"Deleted session {session_id}.")
    else:
        show("Nothing deleted.")


@app.command()
def setup():
    """Select provider and validate a model."""
    registry()
    configure(True)


@app.command()
def forget():
    """Remove current credential and preferences."""
    registry()
    cfg = HOME / "settings.json"
    if cfg.exists() and confirm("Remove active provider key and settings?"):
        identity = json.loads(cfg.read_text())["identity"]
        if identity:
            vault().delete_password("mitracode", identity)
        cfg.unlink()


@app.command()
def resume(session_id: str):
    """Continue from history, without replaying actions."""
    interactive(session_id)


@app.command()
def chat():
    interactive()


def interactive(sid=None):
    db = registry()
    if sid:
        known_session(db, sid)
    gateway = configure()
    sid = sid or db.start()
    mode = "ask"
    custom_agent = None
    history = InMemoryHistory()
    show("Type / for commands or /help for the full list.")
    while True:
        try:
            text = menu_app(f"{sid} {gateway.model} [{mode}] > ", history).run()
            cmd, _, arg = text.partition(" ")
            if cmd == "/exit":
                return
            if cmd == "/agents":
                agents, warnings = discover_agents(Path.cwd())
                show(format_agents(agents, warnings, custom_agent))
            elif cmd == "/agent" and arg:
                agents, warnings = discover_agents(Path.cwd())
                selected = find_agent(agents, arg)
                if selected is None and " " in arg.strip():
                    mode = "agent"
                    run(Path.cwd(), db, sid, gateway, mode, arg, confirm, show,
                        custom_agent)
                elif selected is None:
                    for warning in warnings:
                        show(warning)
                    show(f"Unknown custom agent '{arg.strip()}'.")
                    show(format_agents(agents, (), custom_agent))
                else:
                    for warning in warnings:
                        show(warning)
                    custom_agent = selected
                    if selected.mode:
                        mode = selected.mode
                    show(f"Custom agent '{selected.name}' selected"
                         + (f" — {selected.description}" if selected.description else "")
                         + f". Mode: {mode}.")
            elif cmd == "/agent" and not arg:
                mode = "agent"
                show(f"Current custom agent: {custom_agent.name}" if custom_agent
                     else "No custom agent selected. Run /agents to list them, "
                          "/agent NAME to select one.")
            elif cmd == "/mode" or cmd.removeprefix("/") in MODES and cmd.startswith("/"):
                choice = (arg or choose("Choose mode", list(MODES.items()))) if cmd == "/mode" else cmd[1:]
                if choice in MODES:
                    mode = choice
                    if cmd != "/mode" and arg:
                        run(Path.cwd(), db, sid, gateway, mode, arg, confirm, show,
                            custom_agent)
                elif choice:
                    show("Choose ask, plan or agent.")
            elif cmd in ("/model", "/provider", "/apikey"):
                gateway = configure(True)
            elif cmd in {"/sessions", "/resume"}:
                target = arg if cmd == "/resume" else ""
                if not target:
                    rows = [(key, f"{key}  {state}  {updated} UTC" +
                             ("  (current)" if key == sid else ""))
                            for key, state, updated in db.list()]
                    target = choose("Resume a session in ask mode", rows)
                if target:
                    try:
                        db.check(target)
                    except ValueError:
                        show(f"Unknown session '{target}' for this workspace.")
                        continue
                    sid, mode = target, "ask"
                    history = InMemoryHistory()
                    show("Resumed " + sid)
            elif cmd in {"/files", "/search", "/symbols"}:
                files = snapshot(Path.cwd())
                if cmd == "/files":
                    show(list(files))
                elif cmd == "/search":
                    show(tools.search(files, arg))
                else:
                    show(tools.inspect_python(files, arg))
            elif cmd == "/git":
                if confirm(f"Run Git {arg} in this trusted checkout?"):
                    show(tools.git(arg))
            elif cmd == "/package":
                if confirm(f"Query public PyPI metadata for {arg}?"):
                    show(tools.package(arg))
            elif cmd == "/mcp":
                def allow(message):
                    allowed = confirm(message)
                    db.decision(sid, "MCP " + (arg.split(" ")[0] if arg else "list"), allowed)
                    return allowed
                handle_mcp(arg, allow, show, custom_agent)
            elif cmd in {"/undo", "/run"}:
                if mode != "agent":
                    show("Switch to /mode agent first")
                    continue
                if cmd == "/undo":
                    db.undo(sid, confirm, show)
                else:
                    import time
                    def authorize(operation, message):
                        start = time.monotonic()
                        allowed = confirm(message) and time.monotonic() - start <= 120
                        db.decision(sid, operation, allowed)
                        return allowed
                    result = terminal(snapshot(Path.cwd()), arg, [], authorize)
                    db.log(sid, "tests", json.dumps(result))
                    show(result)
            elif cmd == "/settings":
                show([gateway.provider, gateway.url, gateway.model])
            elif cmd == "/usage":
                show(f"{gateway.tokens} reported tokens since model selection. Cost unknown.")
            elif cmd.startswith("/"):
                show(HELP)
            elif text:
                run(Path.cwd(), db, sid, gateway, mode, text, confirm, show, custom_agent)
        except (KeyboardInterrupt, EOFError):
            db.log(sid, "interrupted", "Check outstanding changes before resuming")
            return
        except Exception as error:
            db.log(sid, "stopped", type(error).__name__)
            show(str(error) if isinstance(error, (RuntimeError, PermissionError, ValueError))
                 else type(error).__name__ + " — stopped. Check history and replan.")


@app.callback(invoke_without_command=True)
def main(ctx: typer.Context,
         version: bool = typer.Option(False, "--version", is_eager=True,
                                      help="Show the MitraCode version and exit.")):
    if version:
        typer.echo(f"mitracode {__version__}")
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        interactive()
