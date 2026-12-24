import pytest
from mitracode.agent import Plan
from mitracode.menu import COMMANDS, matches
from mitracode.policy import guard, test_file as is_test_file
from mitracode.runner import COMMANDS as RUN, NODE_IMAGE, dependencies
from mitracode.workspace import validate

def test_package_json_eligible():
    assert validate("package.json") == ["package.json"]
    with pytest.raises(PermissionError):
        validate("secret.json")
    with pytest.raises(PermissionError):
        validate(".env")

def test_node_runner():
    assert RUN["node"] == ["--test"]
    assert NODE_IMAGE.startswith("node:")
    assert dependencies({}, "node", []) == ()
    with pytest.raises(PermissionError):
        dependencies({}, "node", ["express"])
    plan = Plan(summary="s", tasks=[], tests="t", runner="node")
    assert plan.runner == "node"
    assert "/run node" in COMMANDS
    assert matches("/run n") == [("/run node", COMMANDS["/run node"])]

def test_js_test_file_and_assertion_protection():
    assert is_test_file("tic-tac-toe.test.js")
    assert is_test_file("package.json")
    assert not is_test_file("tic-tac-toe.js")
    old = "const assert=require('node:assert');\nassert.equal(1,1);\n"
    with pytest.raises(PermissionError):
        guard("game.test.js", old, "const assert=require('node:assert');\n")
    guard("game.test.js", old, old + "assert.equal(2,2);\n")
    guard("game.js", None, "module.exports={};\n")

from mitracode.runner import IMAGES, runner_for_files

def test_runner_registry():
    assert runner_for_files({"a.py": ""}) == "unittest"
    assert runner_for_files({"a.js": "", "package.json": "{}"}) == "node"
    assert runner_for_files({"Main.java": ""}) == "java"
    assert runner_for_files({"main.go": "", "main_test.go": ""}) == "go"
    assert runner_for_files({"src/main.rs": "", "Cargo.toml": ""}) == "rust"
    assert runner_for_files({"main.c": ""}) == "c"
    assert runner_for_files({"main.cpp": ""}) == "cpp"
    for name in ("query.sql", "index.html", "style.css"):
        with pytest.raises(RuntimeError, match="No test runner"):
            runner_for_files({name: ""})
    for cmd in ("node", "java", "go", "rust", "c", "cpp"):
        assert cmd in RUN and cmd in IMAGES
        assert dependencies({}, cmd, []) == ()
        with pytest.raises(PermissionError):
            dependencies({}, cmd, ["somepackage"])
        assert Plan(summary="s", tasks=[], tests="t", runner=cmd).runner == cmd
        assert "/run " + cmd in COMMANDS

def test_repair_eligibility_languages():
    for src in ("game.js", "Main.java", "game.go", "src/lib.rs", "game.c", "game.cpp"):
        assert not is_test_file(src), src
    for tst in ("game.test.js", "GameTest.java", "game_test.go",
                "game_test.c", "game_test.cpp", "package.json"):
        assert is_test_file(tst), tst
    old = "assert x == 1;\n"
    with pytest.raises(PermissionError):
        guard("GameTest.java", old, "// removed\n")
