"""MitraCode custom agents: .mitracode/agents/*.agent.md in the project root.

Each file has simple frontmatter (name, description, tools, mode) followed by
Markdown instructions. Invalid files are reported as warnings and skipped;
discovery never crashes the session.
"""
import re
from dataclasses import dataclass, field
from pathlib import Path

from .workspace import clean

AGENTS_DIR = Path(".mitracode") / "agents"
MODES = {"ask", "plan", "agent"}
MAX_BYTES = 65536


@dataclass
class CustomAgent:
    name: str
    description: str = ""
    tools: list = field(default_factory=list)
    mode: str = ""
    instructions: str = ""
    path: str = ""

    def allows_tool(self, alias, tool):
        """Tools entries: 'alias/tool', 'alias/*', '*/tool' or bare 'tool'.

        An empty tools list means no MCP tools are allowed for this agent.
        """
        for entry in self.tools:
            entry = entry.strip()
            if "/" in entry:
                want_alias, _, want_tool = entry.partition("/")
                if want_alias in {"*", alias} and want_tool in {"*", tool}:
                    return True
            elif entry == tool:
                return True
        return False


def _parse_frontmatter(text):
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("missing frontmatter (file must start with ---)")
    meta, current = {}, None
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return meta, "\n".join(lines[index + 1:]).strip()
        item = re.match(r"\s*-\s+(.+)$", line)
        if item and current:
            meta.setdefault(current, []).append(item.group(1).strip().strip("'\""))
            continue
        pair = re.match(r"([A-Za-z_][\w-]*)\s*:\s*(.*)$", line)
        if not pair:
            if line.strip():
                raise ValueError(f"invalid frontmatter line: {line.strip()[:60]}")
            continue
        current, value = pair.group(1).lower(), pair.group(2).strip()
        if value.startswith("[") and value.endswith("]"):
            meta[current] = [part.strip().strip("'\"")
                             for part in value[1:-1].split(",") if part.strip()]
        elif value:
            meta[current] = value.strip("'\"")
        else:
            meta[current] = []
    raise ValueError("frontmatter is not closed with ---")


def parse_agent(text, path=""):
    meta, body = _parse_frontmatter(text)
    name = meta.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("frontmatter needs a name")
    if not body:
        raise ValueError("agent file needs instructions below the frontmatter")
    tools = meta.get("tools") or []
    if isinstance(tools, str):
        tools = [part.strip() for part in tools.split(",") if part.strip()]
    mode = str(meta.get("mode") or "").strip().lower()
    if mode and mode not in MODES:
        raise ValueError(f"mode must be ask, plan or agent, not '{mode}'")
    description = meta.get("description") or ""
    return CustomAgent(name=clean(name.strip())[:80],
                       description=clean(str(description))[:200],
                       tools=[clean(str(tool))[:120] for tool in tools],
                       mode=mode, instructions=clean(body)[:8000], path=path)


def discover_agents(root):
    """Return (agents, warnings) from <root>/.mitracode/agents/*.agent.md."""
    agents, warnings = [], []
    folder = Path(root) / AGENTS_DIR
    try:
        if not folder.is_dir() or folder.is_symlink():
            return agents, warnings
        files = sorted(folder.glob("*.agent.md"))
    except OSError:
        return agents, warnings
    seen = set()
    for file in files:
        label = f".mitracode/agents/{file.name}"
        try:
            if file.is_symlink() or file.stat().st_size > MAX_BYTES:
                raise ValueError("linked or oversized agent file")
            agent = parse_agent(file.read_text(encoding="utf-8"), label)
            if agent.name.casefold() in seen:
                raise ValueError(f"duplicate agent name '{agent.name}'")
            seen.add(agent.name.casefold())
            agents.append(agent)
        except (OSError, UnicodeDecodeError, ValueError) as error:
            warnings.append(f"Skipped {label}: {error}")
    return agents, warnings


def find_agent(agents, name):
    wanted = (name or "").strip().casefold()
    return next((agent for agent in agents if agent.name.casefold() == wanted), None)


def format_agents(agents, warnings=(), current=None):
    lines = list(warnings)
    if not agents:
        lines.append("No custom agents found. Create .mitracode/agents/<name>.agent.md "
                     "in this project (see the README sample), then run /agents.")
        return "\n".join(lines)
    lines.append("Custom agents (.mitracode/agents/):")
    for agent in agents:
        mark = " (current)" if current is not None and agent.name == current.name else ""
        lines.append(f"  {agent.name}{mark}" +
                     (f" — {agent.description}" if agent.description else ""))
    lines.append("Select one with /agent NAME.")
    return "\n".join(lines)
