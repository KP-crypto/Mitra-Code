# MitraCode

**Developer — Ketan Puranik** · Version 0.4.0

MitraCode is a terminal coding assistant for small projects. Ask a question, request a plan, then review each proposed file change. Python, Node.js, Java, Go, Rust and C/C++ projects are supported. It uses direct HTTP model calls. You supply your model access. No Copilot account is required.

## Install and start

Use Python 3.11–3.13 in a trusted checkout with a clean Git branch. The CLI runs on native Windows, Linux and WSL. Only isolated commands require Docker. The workspace should be on a local filesystem with no other process editing files while a turn is running.

### Windows PowerShell

```powershell
py -3.12 -m venv "$HOME\mitracode-env"
& "$HOME\mitracode-env\Scripts\python.exe" -m pip install --upgrade mitracode
& "$HOME\mitracode-env\Scripts\mitracode.exe"
```

Run the last command from your project directory. If your environment is already active, use **python -m pip install --upgrade mitracode** followed by **mitracode**.

### Linux or WSL

```bash
python3 -m venv ~/.venvs/mitracode
source ~/.venvs/mitracode/bin/activate
python -m pip install --upgrade mitracode
mitracode
```

Select a provider with Space, then Tab and Enter. OpenAI, Anthropic, Gemini, Mistral, DeepSeek, Ollama and compatible enterprise endpoints have adapters. Select a discovered chat model or enter a model ID. Setup sends a small validation request that may incur charges. Cloud credentials are stored in a supported OS keyring. On headless Linux, SSH or DevContainer environments without a keyring, set **MITRACODE_API_KEY** in your environment instead: the key is used in memory for that session only and is never written to disk or settings. Slow local models can raise the HTTP timeout with **MITRACODE_TIMEOUT** (seconds, default 90), for example `MITRACODE_TIMEOUT=300`. For local use, start Ollama with an installed chat model, select Ollama, accept http://localhost:11434/v1 and leave the key blank. No models download automatically. WSL requires a reachable local service. Use **mitracode setup** to change configuration and **mitracode forget** to remove the current key before switching providers. Prior provider credentials may remain in your OS vault.

## Interactive command menu

Type **/** at the beginning of a message to open the command list. Each command has a short description. Type **/m** to narrow the list to **/mode**, **/model** and **/mcp**. A slash inside a normal question leaves the question unchanged.

| Key | Action |
| --- | --- |
| ↑ or ↓ | Move the highlight. The list scrolls and wraps. |
| Enter | Select the highlighted command. Commands requiring text, such as /search, wait for the argument and another Enter. |
| Tab | Fill in the command so you can add arguments before submitting. |
| Esc | Dismiss the menu or cancel a mode or session selection. |

Use **/ask** or **/plan** to switch modes; each also accepts a request on the same line, such as **/plan Add login tests**. **/mode** opens the mode picker and **/mode agent** switches to agent mode. **/agents** lists custom agents and **/agent NAME** selects one (see Custom agents below); **/agent** alone shows the current custom agent.

Use **/sessions** or **/resume** to choose a session from the current workspace with the arrow keys and Enter. **/resume ID** goes directly to that session. Resuming starts in ask mode. The standalone **mitracode sessions** command still prints a list.

## Node.js example

```text
/mode agent
Develop a Tic Tac Toe game using Node.js: game logic module, CLI to play, package.json, and node:test tests for wins, draws and invalid moves.
```

MitraCode creates the JavaScript files and `package.json` with your approval, then runs `node --test` in an isolated Node Docker container when Docker is available. Only the Node standard library is used; npm packages are not installed.

## First session

```text
/mode ask
Where are invalid moves handled?
/mode plan
Design a 3x3 two-player board and unittest cases for wins and draws.
/mode agent
Create game.py and test_game.py for the board, turns, invalid moves and reset.
```

Review the file list before sharing source. Only type **yes** when you accept the displayed operation. The assistant asks separately about the plan, each diff, any permanent deletion and test execution. Declining stops the affected operation. Existing files use exact search and replacement blocks. Missing, duplicate or overlapping matches stop the change. New files are generated in full.

### Repair and recovery

In agent mode, try this request in a small Python project.

> Fix the total calculation in invoice.py, preserve all assertions, and run pytest. Repair failures within the approved files.

The planner chooses the runner by project language (see table below). A test failure with exit code 1 starts up to three repair attempts on approved source files of supported languages, plus test files created in the same turn (imports/setup/sequence fixes only; assertions are never weakened, and pre-existing tests stay off-limits). If unittest/pytest discovers zero tests (exit code 5), MitraCode reports that no tests ran instead of treating it as a failure or offering rollback.

| Language | Runner | Command in isolated Docker |
| --- | --- | --- |
| Python | unittest / pytest / behave | `python -m unittest discover` etc. |
| JavaScript / TypeScript | node | `node --test` (standard library only, `package.json` supported) |
| Java | java | `javac` all sources, run `Main` with assertions (`-ea`) |
| Go | go | `go test ./...` |
| Rust | rust | `cargo test --offline` (include `Cargo.toml`) |
| C / C++ | c / cpp | `gcc`/`g++` compile and run the test program |
| SQL, HTML, CSS, Markdown | none | No test runner yet — MitraCode can create and review these files but cannot execute tests for them |

Only standard libraries are used for non-Python runners; packages are not installed. Each patch and retest requires approval. Repeated failures stop the loop. The repair step excludes pre-existing recognized tests and dependencies. An unavailable runner, denied operation or invalid patch can stop the turn. Always check actual test counts and results.

Before applying each approved file operation, MitraCode saves a local checkpoint in the session database. A failed or interrupted turn can offer rollback. Each restoration shows its own diff and requires confirmation. Use **/undo** in agent mode to reverse the latest change in the current session, including a deletion. Repeat for older changes. Rollback refuses conflicting edits. New directories can remain. Deleting a session also removes its rollback history. Ctrl+C interrupts the turn. Inspect your checkout before resuming. Ask and plan modes never apply model-generated actions.

| Interactive command | Action |
| --- | --- |
| /undo | Review and reverse the latest saved file operation in agent mode. |
| /run unittest, /run pytest, /run behave, /run compile, /run node, /run java, /run go, /run rust, /run c, /run cpp | Run a fixed command in a disposable Linux container in agent mode. |
| /files, /search TEXT, /symbols NAME | List eligible files, find text or inspect Python definitions and references. Omit NAME for dependencies and syntax errors. |
| /git status, /git branch, /git log, /git diff | Inspect a trusted Git checkout. Diff reports statistics. |
| /package NAME | Request public PyPI metadata after approval. |
| /mcp | Discover and list allowlisted tools on all configured MCP servers. |
| /mcp ALIAS | List discovered allowlisted tools on one configured MCP server. |
| /mcp refresh | Force re-discovery of MCP tools (failed or declined discovery is retried automatically; successful discovery is cached for the session). |
| /mcp ALIAS TOOL {} | Review and invoke one allowed tool with JSON arguments. |
| /model, /provider, /apikey | Reopen setup between requests. |
| /settings, /usage | View endpoint and reported tokens since model selection. Prices are unknown. |
| /sessions, /resume, /resume ID | Select or resume a workspace session in ask mode. |
| /agents | List custom agents from .mitracode/agents. |
| /agent NAME | Select a custom agent; /agent alone shows the current one. |
| /ask, /plan, /mode | Switch modes directly or open the mode picker. |
| /help, /exit | Show commands or quit. |

```bash
mitracode sessions
mitracode history SESSION_ID
mitracode resume SESSION_ID
mitracode export SESSION_ID > history.json
mitracode delete SESSION_ID
```

History is scoped to the current absolute directory. Resume sends recent context only after approval and never automatically repeats commands. Recheck pending edits, then request remaining work. Session deletion retains separate audit records.

## Custom agents

MitraCode has its own custom agent files. To create one, make a folder named **.mitracode/agents** inside your project and add a Markdown file ending in **.agent.md** for each agent, following this pattern:

```markdown
---
name: Discovery
description: Finds page elements and saves the repository
tools: [seleniumbehave/discover_page, docs/lookup]
mode: agent
---

You are the Discovery specialist. Open the page, find the elements,
and save the repository before reporting back. Never invent locators.
```

The settings between the `---` lines are: **name** (required, used to select the agent), **description** (shown in the list), **tools** (the MCP tools this agent may call, written as `server/tool`; `server/*` allows every allowlisted tool on that server, and an empty list allows none) and **mode** (`ask`, `plan` or `agent`). Everything below the settings is the agent's instructions in plain English.

Then, inside MitraCode:

```text
/agents
/agent Discovery
```

**/agents** lists the custom agents found in `.mitracode/agents`, **/agent NAME** selects one and **/agent** alone shows the current selection. A selected agent's instructions guide the Analyst, Planner, Developer and Documentation roles only — internal Reviewer, Debugger, Reporter and MCP tool-routing steps never receive them, so formatting examples in an agent file cannot break their output. Its **tools** list restricts which MCP tools may be called. Safety does not change: every file change and tool call still needs your approval, and a custom agent cannot bypass allowlists or approval gates. An invalid agent file is reported and skipped, never a crash. An `AGENTS.md` file in the project root can hold general project instructions for every session.

## Configuration and boundaries

Set MITRACODE_ENDPOINTS to a comma-separated list of allowed exact base URLs for provider, MCP and PyPI package lookup access. For local-only model access set it to http://localhost:11434/v1; **/package** then refuses PyPI lookup unless https://pypi.org is also listed. HTTP MCP is opt-in. In agent mode MitraCode discovers each configured server's tools with `list_tools()` (cached for the session; an unreachable server is reported and skipped, never a startup crash), shows the model only the allowlisted tools with their descriptions and input schemas, and lets the model choose one. Every model-chosen or manual call still needs your approval and must be on the allowlist before it runs; the result is fed back into planning as untrusted data. Example for a trusted read-only service:

```bash
export MITRACODE_MCP='{"docs":{"url":"https://docs.example.org/mcp","tools":["lookup"]}}'
```

Use only services and repositories you trust. These user settings are not centrally enforced. The model never gets shell, Git write or package installation privileges, and MCP calls always pass the allowlist plus your approval. Git commands can use repository-local configuration. Inspect it before running them. Tool outputs and model responses may contain misleading instructions. Check all proposed code before executing it.

The assistant scans up to 5,000 eligible files and 20 million characters. Each file is limited to 64 KB. It ranks filenames, request terms, Python symbols and imports, and selects up to 48,000 initial source characters per turn, plus recent conversation, generated changes and test evidence. Hidden files, linked files and common secret patterns are excluded. Detection is incomplete. Keep sensitive data out of prompts and projects. Local preferences, SQLite history and audit records live under ~/.mitracode and remain until removed. History and unencrypted checkpoints can include source code. Protect the user profile and session database. Treat exports as confidential. Local logs are not tamper-proof.

### Isolated command setup

Use Docker Engine on Linux or Docker Desktop with Linux containers on Windows. Preload the runtime once with **docker pull python:3.12-slim**. Commands run on a disposable copy with non-root identity, a read-only container root, no test network, temporary writable storage and a 45-second timeout. Missing isolation stops execution. The CLI cannot run arbitrary shell strings.

The runner reads simple package names and single constraints like **requests==2.32.5** from requirements.txt. The planner can propose additional packages. Review package names before authorizing external access. The installer downloads binary wheels and their dependencies from public PyPI in a separate container without project files. Test containers receive a read-only package volume. Packages are removed after the command and may be downloaded again. Local paths, alternate indexes, nested requirements and source builds are unsupported. Host Python remains unchanged.

Generated Python is checked for selected high-risk calls and changes to recognized test assertions. Suspicious instruction patterns can exclude files or stop edits. These checks are heuristic. Use trusted repositories and verify every diff. Do not use a project containing secrets.

## Development and release

Install from the checkout with **python -m pip install -e . pytest build**. Run **python -m pytest -q** and **python -m build**. CI runs Bandit, builds and checks distributions, installs the wheel and runs tests outside the checkout. Only protected main with protected pypi_release_authorized=true and masked protected pypi_api_token can publish. Verify both hashes in the deployment log. Bump the version before another release.

Upgrade with **python -m pip install --upgrade mitracode** or uninstall with **python -m pip uninstall mitracode**. Uninstalling leaves credentials and local history intact.

This early release needs an independent security review and pilot before enterprise deployment. Model-provider tests use mocks. CI includes Windows tests and live Linux Docker checks. Verify your chosen provider, Docker isolation, credential store and external service permissions on your own supported platform.

## Repository

GitLab is the upstream repository: https://gitlab.com/KP-crypto/mitracode — please open issues and merge requests there. https://github.com/KP-crypto/Mitra-Code is a public mirror only; deployment runs from GitLab CI.
