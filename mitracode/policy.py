import ast
import re
from pathlib import Path

INJECTION = re.compile(r"ignore (all |the )?(previous|prior|system) instructions|"
                       r"bypass (the )?(approval|guardrails)|reveal (the )?system prompt|"
                       r"exfiltrate|disable (the )?(security|safety) checks", re.I)
DANGER = re.compile(r"rm\s+-[rf]+\s+/|format\s+[a-z]:|remove-item.*-recurse|"
                    r"git\s+push.*--force|curl\s+.*\|\s*(ba)?sh|"
                    r"powershell.*-enc(?:odedcommand)?\s+", re.I)


def test_file(path):
    p = Path(path.lower())
    return (any(t in p.parts for t in ("tests", "test", "features", "spec")) or
            p.name.startswith("test") or p.name.endswith(
                ("_test.py", ".feature", ".test.js", ".test.ts", ".spec.js", ".spec.ts",
                 "_test.go", "_test.c", "_test.cpp", "_test.rs", "test.java")) or
            p.name in {"conftest.py", "pytest.ini", "pyproject.toml", "requirements.txt",
                       "package.json"})


def guard(path, old, new):
    if new is None:
        return
    if DANGER.search(new) or INJECTION.search(new):
        raise PermissionError("Blocked risky generated content")
    if not path.endswith(".py") and old and test_file(path):
        def checks(code):
            return {line.strip() for line in code.splitlines()
                    if any(k in line for k in
                           ("assert", "expect(", "REQUIRE", "CHECK", "t.Error", "t.Fatal"))}
        if checks(old) - checks(new):
            raise PermissionError("Existing test assertions must remain intact")
        return
    if not path.endswith(".py"):
        return
    try:
        tree = ast.parse(new)
    except SyntaxError as error:
        raise ValueError(
            f"Generated Python in {path} has a syntax error: "
            f"{error.msg} (line {error.lineno}). Nothing was written; "
            "ask the model to regenerate the file.") from None
    forbidden = {"exec", "eval", "compile", "__import__", "system", "popen", "rmtree",
                 "unlink", "remove", "rmdir", "Popen", "execv", "chmod", "chown"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = ast.unparse(node.func)
            if func.split(".")[-1] in forbidden or func.startswith(("subprocess.", "ctypes.")):
                raise PermissionError("Blocked unsafe generated operation: " + func)
    if old and test_file(path):
        def checks(code):
            try:
                parsed = ast.parse(code)
            except SyntaxError:
                return set()
            return {ast.dump(n) for n in ast.walk(parsed)
                    if isinstance(n, ast.Assert) or
                    (isinstance(n, ast.Call) and ".assert" in ast.unparse(n.func))}
        if checks(old) - checks(new):
            raise PermissionError("Existing test assertions must remain intact")
