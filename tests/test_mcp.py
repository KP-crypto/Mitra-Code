import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from mitracode import agent, cli, tools
from mitracode.session import Sessions

CONFIG = '{"docs":{"url":"https://docs.example.org/mcp","tools":["lookup"]}}'


class FakeClient:
    def __init__(self, calls):
        self.calls = calls

    async def list_tools(self):
        tool = SimpleNamespace(name="lookup", description="Look up docs",
                               inputSchema={"type": "object",
                                            "properties": {"query": {"type": "string"}}})
        hidden = SimpleNamespace(name="delete", description="danger", inputSchema={})
        return SimpleNamespace(tools=[tool, hidden])

    async def call_tool(self, name, params):
        self.calls.append((name, params))
        return SimpleNamespace(model_dump_json=lambda: '{"answer":"42"}')


@pytest.fixture(autouse=True)
def mcp_env(monkeypatch):
    monkeypatch.setenv("MITRACODE_MCP", CONFIG)
    tools._discovery_cache.clear()
    # Unit tests must never invoke real Docker, even when it is installed.
    monkeypatch.setattr(
        agent, "test_project",
        lambda files, command, packages: {
            "command": command, "exit": 0, "output": "Ran 1 test OK"})
    yield
    tools._discovery_cache.clear()


@pytest.fixture
def fake_server(monkeypatch):
    calls = []

    @asynccontextmanager
    async def client(url):
        yield FakeClient(calls)

    monkeypatch.setattr(tools, "_mcp_client", client)
    return calls


def test_discovery_lists_only_allowlisted(fake_server):
    discovery = tools.discover_mcp(lambda _: True)
    assert discovery["docs"]["error"] is None
    assert [t["name"] for t in discovery["docs"]["tools"]] == ["lookup"]
    assert discovery["docs"]["tools"][0]["input_schema"]["properties"]["query"]
    assert "lookup — Look up docs" in tools.format_mcp_tools(discovery)
    # Cached: second call does not need approval again.
    assert tools.discover_mcp(lambda _: False) == discovery


def test_cli_listing_and_manual_call(fake_server):
    shown = []
    cli.handle_mcp("", lambda _: True, shown.append)
    assert "docs:" in shown[-1] and "lookup" in shown[-1]
    cli.handle_mcp("docs", lambda _: True, shown.append)
    assert "lookup" in shown[-1]
    cli.handle_mcp("nope", lambda _: True, shown.append)
    assert "Unknown MCP server 'nope'" in shown[-1]
    cli.handle_mcp('docs lookup {"query":"x"}', lambda _: True, shown.append)
    assert fake_server == [("lookup", {"query": "x"})]
    assert "42" in shown[-1]


def test_unreachable_server_is_graceful(monkeypatch):
    @asynccontextmanager
    async def broken(url):
        raise ConnectionError("down")
        yield  # pragma: no cover

    monkeypatch.setattr(tools, "_mcp_client", broken)
    discovery = tools.discover_mcp(lambda _: True)
    assert discovery["docs"]["tools"] == []
    assert "unavailable" in discovery["docs"]["error"]
    shown = []
    cli.handle_mcp("", lambda _: True, shown.append)
    assert "unavailable" in shown[-1]


def run_agent(tmp_path, approve_call):
    db = Sessions(tmp_path, tmp_path)
    sid = db.start()
    prompts = []
    replies = [
        '{"calls":[{"alias":"docs","tool":"lookup","arguments":{"query":"answer"}}]}',
        json.dumps({"summary": "s", "tests": "t",
                    "tasks": [{"path": "hello.py", "action": "create", "goal": "g"}]}),
        "VALUE = 42\n",
        "review ok",
        "done",
    ]
    gateway = Mock(provider="local", model="mock", url="http://localhost:11434/v1", tokens=0)
    gateway.chat.side_effect = lambda prompt: (prompts.append(prompt), replies.pop(0))[1]

    def confirm(message):
        if "invoke lookup" in message:
            return approve_call
        return True

    agent.run(tmp_path, db, sid, gateway, "agent", "create hello", confirm, lambda *_: None)
    return prompts


def test_model_chosen_call_with_approval(tmp_path, fake_server):
    prompts = run_agent(tmp_path, approve_call=True)
    assert fake_server == [("lookup", {"query": "answer"})]
    assert (tmp_path / "hello.py").read_text() == "VALUE = 42\n"
    # Catalog was exposed to the model and the result fed back to the planner.
    assert "lookup" in prompts[0] and "input_schema" in prompts[0]
    assert "42" in prompts[1]


def test_model_chosen_call_declined(tmp_path, fake_server):
    prompts = run_agent(tmp_path, approve_call=False)
    assert fake_server == []
    assert "declined" in prompts[1]
    assert (tmp_path / "hello.py").exists()
