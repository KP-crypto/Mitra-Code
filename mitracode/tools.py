"""Read-only workspace tools and explicitly approved external integrations."""
import ast
import json
import re
import os
import shutil
import subprocess
from contextlib import asynccontextmanager

import httpx

from .workspace import clean


def inspect_python(files, symbol=""):
    result = {}
    for name, source in files.items():
        if not name.endswith(".py"):
            continue
        try:
            tree = ast.parse(source, name)
        except (SyntaxError, RecursionError) as error:
            result[name] = {"error": str(error)}
            continue
        items = []
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if not symbol or node.name == symbol:
                    items.append([node.lineno, "definition", node.name])
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                if not symbol:
                    items.append([node.lineno, "dependency", ast.unparse(node)])
            elif symbol and isinstance(node, (ast.Name, ast.Attribute)):
                if getattr(node, "id", getattr(node, "attr", None)) == symbol:
                    items.append([node.lineno, "reference", symbol])
        if items:
            result[name] = sorted(items)
    return result


def search(files, query):
    return [(name, i, line[:250]) for name, data in files.items()
            for i, line in enumerate(data.splitlines(), 1)
            if query.casefold() in line.casefold()][:100]


def git(command):
    options = {"status": ["status", "--short", "--ignore-submodules=all"],
               "log": ["log", "-10", "--oneline", "--no-show-signature"],
               "diff": ["diff", "--no-ext-diff", "--no-textconv", "--stat", "--ignore-submodules=all"],
               "branch": ["branch", "--show-current"]}
    args = options[command]
    exe = shutil.which("git", path="/usr/bin:/usr/local/bin")
    if not exe:
        raise RuntimeError("Git unavailable")
    result = subprocess.run([exe, "--no-pager", "--no-optional-locks",
                             "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
                             *args], env={"PATH": "/usr/bin", "GIT_CONFIG_NOSYSTEM": "1",
                                          "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"},
                            capture_output=True, timeout=10, check=False)
    return clean((result.stdout + result.stderr)[:10000].decode(errors="replace"))


def package(name):
    if not re.fullmatch("[A-Za-z0-9_.-]{1,100}", name):
        raise ValueError("Invalid package")
    policy = os.getenv("MITRACODE_ENDPOINTS")
    if policy and "https://pypi.org" not in [v.strip() for v in policy.split(",")]:
        raise PermissionError(
            "PyPI lookup is outside the MITRACODE_ENDPOINTS policy; "
            "add https://pypi.org to allow /package")
    data = httpx.get(f"https://pypi.org/pypi/{name}/json", timeout=10, trust_env=False)
    data.raise_for_status()
    info = data.json()["info"]
    return {key: info.get(key) for key in ("name", "version", "summary", "requires_python")}


def mcp_config():
    """Configured MCP servers from MITRACODE_MCP, or {} when unset."""
    raw = os.environ.get("MITRACODE_MCP", "").strip()
    if not raw:
        return {}
    try:
        config = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ValueError("MITRACODE_MCP is not valid JSON") from error
    if not isinstance(config, dict):
        raise ValueError("MITRACODE_MCP must be a JSON object of alias to server")
    return config


@asynccontextmanager
async def _mcp_client(url):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async with streamable_http_client(url) as (read, write, _):
        async with ClientSession(read, write) as client:
            await client.initialize()
            yield client


def _tool_info(item):
    schema = getattr(item, "inputSchema", None) or getattr(item, "input_schema", None) or {}
    return {"name": item.name,
            "description": clean(getattr(item, "description", "") or ""),
            "input_schema": schema}


async def mcp_discover(approve, aliases=None):
    """List allowlisted tools per configured server; errors are reported, not raised."""
    import asyncio
    from .providers import validate

    config = mcp_config()
    wanted = list(aliases) if aliases else list(config)
    discovery = {}
    for alias in wanted:
        spec = config.get(alias)
        if not isinstance(spec, dict) or not spec.get("url"):
            discovery[alias] = {"tools": [], "error": f"Unknown MCP server '{alias}'"}
            continue
        url = spec["url"]
        allowed = list(spec.get("tools") or [])
        try:
            validate("Enterprise", url)
            if not approve(f"Connect to MCP server '{alias}' ({url}) and list its tools?"):
                discovery[alias] = {"tools": [], "error": "Discovery declined"}
                continue
            async def _list():
                async with _mcp_client(url) as client:
                    return (await client.list_tools()).tools
            items = await asyncio.wait_for(_list(), 30)
            discovery[alias] = {"tools": [_tool_info(item) for item in items
                                          if item.name in allowed],
                                "error": None}
        except Exception as error:  # unreachable/invalid server must not crash the session
            discovery[alias] = {"tools": [],
                                "error": clean(f"MCP server '{alias}' unavailable: "
                                               f"{type(error).__name__}")}
    return discovery


# Only successful discoveries are cached, per alias. A declined or failed
# discovery is retried on the next call instead of blocking the session.
_discovery_cache = {}


def discover_mcp(approve, aliases=None, refresh=False):
    """Cached (per CLI session/process) synchronous discovery.

    Successful entries stay cached; failed/declined entries are not cached
    and are retried next time. refresh=True forces re-discovery.
    """
    import asyncio

    wanted = list(aliases) if aliases else list(mcp_config())
    if refresh:
        for alias in wanted:
            _discovery_cache.pop(alias, None)
    missing = [alias for alias in wanted if alias not in _discovery_cache]
    fresh = asyncio.run(mcp_discover(approve, missing)) if missing else {}
    for alias, info in fresh.items():
        if not info.get("error"):
            _discovery_cache[alias] = info
    return {alias: _discovery_cache.get(alias, fresh.get(
        alias, {"tools": [], "error": f"Unknown MCP server '{alias}'"}))
        for alias in wanted}


def format_mcp_tools(discovery):
    if not discovery:
        return ("No MCP servers configured. Set MITRACODE_MCP to a JSON object, "
                'for example {"docs":{"url":"https://docs.example.org/mcp","tools":["lookup"]}}.')
    lines = []
    for alias, info in discovery.items():
        if info.get("error"):
            lines.append(f"{alias}: {info['error']}")
        elif not info["tools"]:
            lines.append(f"{alias}: no allowlisted tools discovered")
        else:
            lines.append(f"{alias}:")
            for tool in info["tools"]:
                lines.append(f"  {tool['name']}" +
                             (f" — {tool['description']}" if tool["description"] else ""))
    return "\n".join(lines)


async def mcp_call(alias, tool, params, approve, custom_agent=None):
    from .providers import validate

    config = mcp_config()
    if alias not in config:
        raise PermissionError(f"Unknown MCP server '{alias}'")
    spec = config[alias]
    url = spec["url"]
    validate("Enterprise", url)
    if tool and tool not in (spec.get("tools") or []):
        raise PermissionError("Unapproved MCP tool")
    if tool and custom_agent is not None and not custom_agent.allows_tool(alias, tool):
        raise PermissionError(
            f"Custom agent '{custom_agent.name}' does not allow MCP tool {alias}/{tool}")
    if not approve(f"Connect to {url} and " + (f"invoke {tool} with {params}" if tool else "list tools")):
        raise PermissionError("Denied")
    async with _mcp_client(url) as client:
        if not tool:
            return [item.name for item in (await client.list_tools()).tools
                    if item.name in (spec.get("tools") or [])]
        result = await client.call_tool(tool, params)
        dump = getattr(result, "model_dump_json", None)
        return (dump() if dump else clean(str(result)))[:10000]
