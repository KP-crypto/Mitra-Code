import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from mitracode import agent, cli, tools
from mitracode.custom_agents import (CustomAgent, discover_agents, find_agent,
                                     format_agents, parse_agent)
from mitracode.session import Sessions

SAMPLE = """---
name: Discovery
description: Finds page elements and saves the repository
tools: [seleniumbehave/discover_page, docs/lookup]
mode: agent
---

You are the Discovery specialist. Open the page, find elements,
and save the repository before reporting back.
"""


def write_agent(root, filename, text):
    folder = root / ".mitracode" / "agents"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / filename).write_text(text)


def test_parse_sample_and_block_tools():
    parsed = parse_agent(SAMPLE)
    assert parsed.name == "Discovery"
    assert parsed.mode == "agent"
    assert parsed.tools == ["seleniumbehave/discover_page", "docs/lookup"]
    assert "Discovery specialist" in parsed.instructions
    block = parse_agent("---\nname: Reviewer\ntools:\n  - docs/*\n  - search\n---\nReview only.\n")
    assert block.tools == ["docs/*", "search"]
    assert block.allows_tool("docs", "anything")
    assert block.allows_tool("other", "search")
    assert not block.allows_tool("docs2", "lookup")


@pytest.mark.parametrize("text", [
    "no frontmatter\n",
    "---\ndescription: x\n---\nBody\n",
    "---\nname: X\nmode: turbo\n---\nBody\n",
    "---\nname: X\n---\n",
    "---\nname: X\nBody without closing\n",
])
def test_parse_invalid(text):
    with pytest.raises(ValueError):
        parse_agent(text)


def test_discovery_listing_and_invalid_skipped(tmp_path):
    write_agent(tmp_path, "discovery.agent.md", SAMPLE)
    write_agent(tmp_path, "broken.agent.md", "not an agent file")
    write_agent(tmp_path, "ignored.md", SAMPLE)
    agents, warnings = discover_agents(tmp_path)
    assert [item.name for item in agents] == ["Discovery"]
    assert len(warnings) == 1 and "broken.agent.md" in warnings[0]
    listing = format_agents(agents, warnings)
    assert "Discovery — Finds page elements" in listing
    assert "Skipped" in listing
    assert find_agent(agents, "discovery").name == "Discovery"
    assert find_agent(agents, "nope") is None
    empty, _ = discover_agents(tmp_path / "elsewhere")
    assert empty == [] and "No custom agents" in format_agents(empty)


def test_cli_select_unknown_and_current(tmp_path, monkeypatch):
    write_agent(tmp_path, "discovery.agent.md", SAMPLE)
    monkeypatch.chdir(tmp_path)
    db = Mock()
    db.start.return_value = "one"
    monkeypatch.setattr(cli, "registry", lambda: db)
    monkeypatch.setattr(cli, "configure", lambda: Mock(model="local"))
    inputs = iter(["/agents", "/agent", "/agent Nope", "/agent Discovery",
                   "/agent", "hello", "/exit"])
    monkeypatch.setattr(cli, "menu_app", lambda *_: Mock(run=lambda: next(inputs)))
    shown, calls = [], []
    monkeypatch.setattr(cli, "show", shown.append)
    monkeypatch.setattr(cli, "run", lambda *a: calls.append(a))
    cli.interactive()
    text = "\n".join(str(item) for item in shown)
    assert "Discovery — Finds page elements" in text
    assert "No custom agent selected" in text
    assert "Unknown custom agent 'Nope'" in text
    assert "Custom agent 'Discovery' selected" in text
    assert "Current custom agent: Discovery" in text
    assert calls[0][4] == "agent" and calls[0][8].name == "Discovery"


def test_mcp_allowlist_enforced_for_custom_agent(monkeypatch):
    monkeypatch.setenv("MITRACODE_MCP",
                       '{"docs":{"url":"https://docs.example.org/mcp","tools":["lookup"]}}')
    calls = []

    class FakeClient:
        async def call_tool(self, name, params):
            calls.append(name)
            return SimpleNamespace(model_dump_json=lambda: '{"ok":true}')

    @asynccontextmanager
    async def client(url):
        yield FakeClient()

    monkeypatch.setattr(tools, "_mcp_client", client)
    blocked = CustomAgent(name="Strict", tools=["other/tool"])
    with pytest.raises(PermissionError, match="does not allow"):
        asyncio.run(tools.mcp_call("docs", "lookup", {}, lambda _: True,
                                   custom_agent=blocked))
    assert calls == []
    allowed = CustomAgent(name="Docs", tools=["docs/lookup"])
    result = asyncio.run(tools.mcp_call("docs", "lookup", {}, lambda _: True,
                                        custom_agent=allowed))
    assert calls == ["lookup"] and "ok" in result


def test_instructions_reach_model(tmp_path):
    db = Sessions(tmp_path, tmp_path)
    sid = db.start()
    prompts = []
    gateway = Mock(provider="local", model="mock",
                   url="http://localhost:11434/v1", tokens=0)
    gateway.chat.side_effect = lambda prompt: (prompts.append(prompt), "answer")[1]
    custom = parse_agent(SAMPLE)
    agent.run(tmp_path, db, sid, gateway, "ask", "where?", lambda _: True,
              lambda *_: None, custom)
    assert "Custom agent 'Discovery' instructions" in prompts[0]
    assert "Discovery specialist" in prompts[0]
