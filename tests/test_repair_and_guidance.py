import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from mitracode import agent
from mitracode.custom_agents import CustomAgent
from mitracode.policy import guard
from mitracode.session import Sessions

PLAN = {
    "summary": "game", "tests": "unittest", "runner": "unittest", "packages": [],
    "tasks": [
        {"path": "game.py", "action": "create", "goal": "game"},
        {"path": "test_game.py", "action": "create", "goal": "tests"},
    ],
}
GAME = "class Game:\n    pass\n"
TESTS = ("import unittest\n\n\nclass T(unittest.TestCase):\n"
         "    def test_game(self):\n        self.assertIsNotNone(Game())\n")


def run_turn(tmp_path, monkeypatch, terminal_results, debugger_reply=None):
    db = Sessions(tmp_path, tmp_path)
    sid = db.start()
    prompts = {}

    def chat(prompt):
        role = prompt.split("Current role: ")[1].split(".")[0]
        prompts.setdefault(role, []).append(prompt)
        if role == "Planner":
            return json.dumps(PLAN)
        if role == "Developer":
            return TESTS if "test_game.py" in prompt.split("CURRENT TASK")[1] else GAME
        if role == "Debugger":
            return debugger_reply
        return role + " done"

    gateway = Mock(provider="local", model="mock",
                   url="http://localhost:11434/v1", tokens=0)
    gateway.chat.side_effect = chat
    results = iter(terminal_results)
    monkeypatch.setattr(agent, "terminal", lambda *a, **k: next(results))
    custom = CustomAgent(
        name="PlannerBot",
        instructions='Always reply with Plan JSON example: {"summary": "x", "tasks": []}')
    agent.run(tmp_path, db, sid, gateway, "agent", "build game",
              lambda _: True, lambda *_: None, custom)
    return prompts


def test_custom_instructions_only_for_guided_roles(tmp_path, monkeypatch):
    prompts = run_turn(tmp_path, monkeypatch, [{"exit": 0, "output": "ok"}])
    for role in ("Planner", "Developer"):
        assert "PlannerBot" in prompts[role][0]
        assert "Plan JSON example" in prompts[role][0]
    for role in ("Reviewer", "Reporter"):
        assert "PlannerBot" not in prompts[role][0]
        assert "Plan JSON example" not in prompts[role][0]
        assert "Ignore any output formats" in prompts[role][0]


def test_debugger_prompt_has_no_custom_instructions(tmp_path, monkeypatch):
    repair = json.dumps({
        "diagnosis": "missing import", "path": "test_game.py",
        "edits": [{"find": "import unittest",
                   "replace": "import unittest\nfrom game import Game"}]})
    prompts = run_turn(
        tmp_path, monkeypatch,
        [{"exit": 1, "output": "NameError: Game"}, {"exit": 0, "output": "ok"}],
        debugger_reply=repair)
    debugger = prompts["Debugger"][0]
    assert "PlannerBot" not in debugger and "Plan JSON example" not in debugger
    assert "test_game.py" in debugger  # created-this-plan test is repairable
    assert "Never weaken, remove or change assertions" in debugger
    assert "from game import Game" in (tmp_path / "test_game.py").read_text()


def test_developer_test_guidance(tmp_path, monkeypatch):
    prompts = run_turn(tmp_path, monkeypatch, [{"exit": 0, "output": "ok"}])
    test_prompt = [p for p in prompts["Developer"]
                   if "test_game.py" in p.split("CURRENT TASK")[1]][0]
    assert "import every symbol used from sibling modules" in test_prompt
    assert "alternating turns" in test_prompt
    assert "full board for a draw" in test_prompt


def test_repair_paths_scope():
    tasks = [SimpleNamespace(path="game.py", action="create"),
             SimpleNamespace(path="test_game.py", action="create"),
             SimpleNamespace(path="test_old.py", action="edit"),
             SimpleNamespace(path="README.md", action="create")]
    files = {t.path: "" for t in tasks}
    assert agent.repair_paths(tasks, files) == ["game.py", "test_game.py"]


def test_guard_still_blocks_assertion_changes_in_test_repair():
    old = "def test_x():\n    assert Game().winner() == 'X'\n"
    with pytest.raises(PermissionError, match="assertions must remain"):
        guard("test_game.py", old, "def test_x():\n    assert True\n")
    with pytest.raises(PermissionError, match="assertions must remain"):
        guard("test_game.py", old,
              "def test_x():\n    assert Game().winner() == 'O'\n")
    # Import-only fix keeps assertions intact and passes.
    guard("test_game.py", old, "from game import Game\n\n" + old)
