"""Acceptance tests for the 0.4.0 issue list (GitLab issues draft)."""
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from mitracode import agent, cli, providers, tools
from mitracode.policy import guard
from mitracode.session import Sessions

PLAN = {"summary": "s", "tests": "t", "runner": "unittest", "packages": [],
        "tasks": [{"path": "hello.py", "action": "create", "goal": "g"}]}


def run_turn(tmp_path, monkeypatch, replies, terminal_result=None, confirm=None):
    db = Sessions(tmp_path, tmp_path)
    sid = db.start()
    prompts, queue = [], list(replies)
    gateway = Mock(provider="local", model="mock",
                   url="http://localhost:11434/v1", tokens=0)
    gateway.chat.side_effect = lambda p: (prompts.append(p), queue.pop(0))[1]
    monkeypatch.setattr(agent, "terminal",
                        lambda *a, **k: terminal_result or {"exit": 0, "output": "ok"})
    shown = []
    status = agent.turn(tmp_path, db, sid, gateway, "agent", "create hello",
                        confirm or (lambda _: True), shown.append)
    return status, prompts, shown


# Issue 2: exit 5 = no tests ran, not failure / rollback
def test_exit5_is_no_tests_not_failure(tmp_path, monkeypatch):
    assert agent.no_tests_ran({"exit": 5}, "unittest")
    assert agent.no_tests_ran({"exit": 5}, "pytest")
    assert not agent.no_tests_ran({"exit": 5}, "node")
    assert not agent.no_tests_ran({"exit": 1}, "unittest")
    status, prompts, shown = run_turn(
        tmp_path, monkeypatch,
        [json.dumps(PLAN), "VALUE = 42\n", "review", "report"],
        terminal_result={"exit": 5, "output": "Ran 0 tests\nNO TESTS RAN"})
    assert status is None  # not "failed", so run() offers no rollback
    assert (tmp_path / "hello.py").exists()
    assert any("No tests ran" in line for line in shown)
    assert "zero tests ran" in prompts[-1]  # Reporter told explicitly


# Issue 3: parse hardening, examples, corrective retry, graceful failure
@pytest.mark.parametrize("raw", [
    '{"summary":"s","tasks":[],"tests":"t"}',
    '```json\n{"summary":"s","tasks":[],"tests":"t"}\n```',
    '```\n{"summary":"s","tasks":[],"tests":"t"}\n```',
    'Here is the plan: {"summary":"s","tasks":[],"tests":"t"} hope it helps',
    '{"summary":"a } brace in string","tasks":[],"tests":"t"} trailing',
])
def test_parse_tolerates_fences_and_commentary(raw):
    assert agent.parse(agent.Plan, raw).tests == "t"


def test_parse_rejects_no_json():
    with pytest.raises(ValueError, match="No JSON"):
        agent.parse(agent.Plan, "no json here")


def test_planner_prompt_uses_example_not_schema(tmp_path, monkeypatch):
    _, prompts, _ = run_turn(
        tmp_path, monkeypatch,
        [json.dumps(PLAN), "VALUE = 42\n", "review", "report"])
    assert '"summary": "Create hello.py"' in prompts[0]
    assert "$defs" not in prompts[0] and "model_json_schema" not in prompts[0]


def test_invalid_json_gets_one_corrective_retry(tmp_path, monkeypatch):
    schema_echo = json.dumps({"$defs": {}, "properties": {}, "title": "Plan"})
    status, prompts, shown = run_turn(
        tmp_path, monkeypatch,
        [schema_echo, json.dumps(PLAN), "VALUE = 42\n", "review", "report"])
    assert (tmp_path / "hello.py").exists()
    assert "previous reply was not valid Plan JSON" in prompts[1]
    assert any("asking it to correct once" in line for line in shown)


def test_invalid_json_twice_fails_gracefully(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="invalid JSON twice"):
        run_turn(tmp_path, monkeypatch, ["not json", "still not json"])


# Issue 5: failed/declined discovery not cached; /mcp refresh
@pytest.fixture
def mcp_config_env(monkeypatch):
    monkeypatch.setenv(
        "MITRACODE_MCP",
        '{"docs":{"url":"https://docs.example.org/mcp","tools":["lookup"]}}')
    tools._discovery_cache.clear()
    yield
    tools._discovery_cache.clear()


def fake_client(calls):
    @asynccontextmanager
    async def client(url):
        calls.append(url)
        tool = SimpleNamespace(name="lookup", description="d", inputSchema={})
        yield SimpleNamespace(
            list_tools=lambda: _async(SimpleNamespace(tools=[tool])))
    return client


async def _async(value):
    return value


def test_declined_discovery_is_retried(mcp_config_env, monkeypatch):
    calls = []
    monkeypatch.setattr(tools, "_mcp_client", fake_client(calls))
    declined = tools.discover_mcp(lambda _: False)
    assert declined["docs"]["error"] == "Discovery declined"
    assert tools._discovery_cache == {}
    approved = tools.discover_mcp(lambda _: True)
    assert approved["docs"]["error"] is None
    assert len(calls) == 1
    # Successful discovery stays cached: no new approval/connection.
    assert tools.discover_mcp(lambda _: False) == approved
    assert len(calls) == 1
    # /mcp refresh forces re-discovery.
    shown = []
    cli.handle_mcp("refresh", lambda _: True, shown.append)
    assert len(calls) == 2 and "lookup" in shown[-1]


def test_failed_discovery_is_retried(mcp_config_env, monkeypatch):
    @asynccontextmanager
    async def broken(url):
        raise ConnectionError("down")
        yield  # pragma: no cover

    monkeypatch.setattr(tools, "_mcp_client", broken)
    assert "unavailable" in tools.discover_mcp(lambda _: True)["docs"]["error"]
    assert tools._discovery_cache == {}
    calls = []
    monkeypatch.setattr(tools, "_mcp_client", fake_client(calls))
    assert tools.discover_mcp(lambda _: True)["docs"]["error"] is None


# Issue 6: guard SyntaxError is a clear ValueError
def test_guard_syntax_error_is_clear():
    with pytest.raises(ValueError, match="syntax error"):
        guard("game.py", None, "def broken(:\n")
    guard("game.py", None, "VALUE = 42\n")  # valid code still passes


# Issue 8: ephemeral session-only API key
def test_session_api_key_from_env(monkeypatch):
    monkeypatch.delenv("MITRACODE_API_KEY", raising=False)
    assert providers.session_api_key() == ""
    monkeypatch.setenv("MITRACODE_API_KEY", "  session-only  ")
    assert providers.session_api_key() == "session-only"


def test_configure_uses_env_key_without_keyring(tmp_path, monkeypatch):
    monkeypatch.setattr(providers, "HOME", tmp_path)
    (tmp_path / "settings.json").write_text(json.dumps(
        {"provider": "OpenAI", "url": "https://api.openai.com/v1",
         "model": "demo", "identity": ""}))
    monkeypatch.setenv("MITRACODE_API_KEY", "session-only-key")

    def no_vault():
        raise AssertionError("vault must not be touched with env key")

    monkeypatch.setattr(providers, "vault", no_vault)
    gateway = providers.configure()
    assert gateway.provider == "OpenAI" and gateway.model == "demo"
    assert "session-only-key" not in (tmp_path / "settings.json").read_text()


# Issue 9: MITRACODE_TIMEOUT
def test_timeout_env(monkeypatch):
    monkeypatch.delenv("MITRACODE_TIMEOUT", raising=False)
    assert providers.timeout_seconds() == 90
    monkeypatch.setenv("MITRACODE_TIMEOUT", "300")
    assert providers.timeout_seconds() == 300
    gateway = providers.Gateway("Ollama", "http://localhost:11434/v1", "m")
    assert gateway.client.timeout.read == 300


@pytest.mark.parametrize("raw", ["abc", "0", "-5", "99999"])
def test_timeout_env_invalid(monkeypatch, raw):
    monkeypatch.setenv("MITRACODE_TIMEOUT", raw)
    with pytest.raises(ValueError, match="MITRACODE_TIMEOUT"):
        providers.timeout_seconds()


# Issue 10: /package respects MITRACODE_ENDPOINTS
def test_package_blocked_by_endpoint_policy(monkeypatch):
    monkeypatch.setenv("MITRACODE_ENDPOINTS", "http://localhost:11434/v1")
    with pytest.raises(PermissionError, match="MITRACODE_ENDPOINTS"):
        tools.package("requests")


def test_package_allowed_when_pypi_in_policy(monkeypatch):
    monkeypatch.setenv(
        "MITRACODE_ENDPOINTS", "http://localhost:11434/v1, https://pypi.org")
    monkeypatch.setattr(tools.httpx, "get", lambda *a, **k: SimpleNamespace(
        raise_for_status=lambda: None,
        json=lambda: {"info": {"name": "requests", "version": "2.0",
                               "summary": "s", "requires_python": ">=3.8"}}))
    assert tools.package("requests")["version"] == "2.0"
