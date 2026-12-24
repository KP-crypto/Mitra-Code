"""Select relevant source and apply exact, non-overlapping replacements."""
import ast
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    find: str = Field(min_length=1)
    replace: str


class Patch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    edits: list[Edit] = Field(min_length=1, max_length=30)


class Repair(Patch):
    path: str
    diagnosis: str


def apply(source, patch):
    spans = []
    for edit in patch.edits:
        def normalize(value):
            value = value.replace("\r\n", "\n")
            return value.replace("\n", "\r\n") if "\r\n" in source else value
        old, new = normalize(edit.find), normalize(edit.replace)
        start = source.find(old)
        if start < 0 or source.find(old, start + 1) >= 0 or old == new:
            raise ValueError("Patch anchor missing, ambiguous or unchanged")
        spans.append((start, start + len(old), new))
    end = len(source)
    for start, stop, new in sorted(spans, reverse=True):
        if stop > end:
            raise ValueError("Overlapping patches")
        source = source[:start] + new + source[stop:]
        end = start
    return source


def terms(text):
    return set(re.findall(r"[a-z][a-z0-9_]{2,}", text.lower()))


def select(files, request, budget=48000):
    words = terms(request) - {"the", "for", "and", "with", "from", "this", "that"}
    scores, links = {}, {}
    modules = {}
    for path in files:
        modules.setdefault(Path(path).stem, set()).add(path)
    for path, data in files.items():
        scores[path] = (1000 * (path.lower() in request.lower()) +
                        100 * (path == "AGENTS.md") +
                        12 * len(words & terms(path.replace("_", " "))) +
                        len(words & terms(data)))
        links[path] = set()
        if not path.endswith(".py"):
            continue
        try:
            for node in ast.walk(ast.parse(data)):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    scores[path] += 25 * (node.name.lower() in words)
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = [item.name for item in node.names]
                    if isinstance(node, ast.ImportFrom) and node.module:
                        names.append(node.module)
                    for name in names:
                        links[path].update(modules.get(name.split(".")[-1], ()))
        except (SyntaxError, RecursionError):
            continue
    strongest = sorted(scores, key=scores.get, reverse=True)[:5]
    for path in strongest:
        if scores[path] > 0:
            for other in links[path]:
                scores[other] += 8
    selected = {}
    for path in sorted(files, key=lambda k: (-scores[k], k)):
        data = files[path]
        if len(data) > budget:
            if scores[path] and budget >= 4096:
                pos = next((m.start() for m in re.finditer(r"\w+", data)
                            if m.group().lower() in words), 0)
                start = min(max(0, pos - budget // 2), len(data) - budget)
                selected[path] = "[partial excerpt]\n" + data[start:start + budget - 18]
                break
            continue
        selected[path] = data
        budget -= len(data)
    return selected
