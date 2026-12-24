"""Interactive slash commands. The menu never handles approval or credential prompts."""
from prompt_toolkit.application import Application
from prompt_toolkit.filters import Condition, is_done
from prompt_toolkit.history import InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import ConditionalContainer, HSplit, Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.widgets import TextArea

MODES = {"ask": "Ask a question", "plan": "Plan changes", "agent": "Develop with approvals"}
COMMANDS = {
    **{"/" + key: value for key, value in MODES.items()},
    "/mode": "Choose a mode",
    "/model": "Change the model",
    "/provider": "Change the provider",
    "/apikey": "Update credentials",
    "/sessions": "Browse workspace sessions",
    "/resume": "Resume a session in ask mode",
    "/usage": "Show reported token usage",
    "/settings": "Show provider and model",
    "/files": "List eligible files",
    "/search": "Find text in files",
    "/symbols": "Inspect Python symbols",
    "/git status": "Inspect the working tree",
    "/git branch": "Show the active branch",
    "/git log": "Show recent commits",
    "/git diff": "Show change statistics",
    "/package": "Look up a PyPI package",
    "/mcp": "List or invoke approved MCP tools",
    "/agents": "List custom agents (.mitracode/agents)",
    "/agent": "Select a custom agent by name",
    "/run unittest": "Run unittest discovery",
    "/run pytest": "Run pytest",
    "/run behave": "Run Behave scenarios",
    "/run compile": "Check Python compilation",
    "/run node": "Run Node.js tests (node --test)",
    "/run java": "Compile and run Java Main with assertions",
    "/run go": "Run go test ./...",
    "/run rust": "Run cargo test",
    "/run c": "Compile and run C test program",
    "/run cpp": "Compile and run C++ test program",
    "/undo": "Review the last change for rollback",
    "/help": "Show commands",
    "/exit": "Exit MitraCode",
}
ARGS = {"/search": "TEXT", "/package": "NAME", "/mcp": "[ALIAS [TOOL JSON]]"}
HELP = "\n".join(f"{(key + ' ' + ARGS.get(key, '')).strip():<24} {value}"
                 for key, value in COMMANDS.items())


def matches(text):
    if not text.startswith("/"):
        return []
    options = COMMANDS
    if text.startswith("/mode "):
        options = {"/mode " + mode: desc for mode, desc in MODES.items()}
    return [(key, desc) for key, desc in options.items() if key.startswith(text)]


def menu_app(label, history=None, **io):
    field = TextArea(prompt=label, multiline=False, history=history or InMemoryHistory())
    keys = KeyBindings()
    index = 0
    hidden = False

    def reset(_):
        nonlocal index, hidden
        choices = matches(field.text)
        index = next((i for i, (cmd, _) in enumerate(choices) if cmd == field.text), 0)
        hidden = False

    field.buffer.on_text_changed += reset
    visible = Condition(lambda: not hidden and bool(matches(field.text)))

    def render():
        rows = matches(field.text)
        start = max(0, min(index - 4, len(rows) - 8))
        fragments = []
        for i, (cmd, desc) in enumerate(rows[start:start + 8], start):
            fragments.append(("reverse bold" if i == index else "",
                              f"{'> ' if i == index else '  '}{cmd:<16} {desc}\n"))
        fragments.append(("italic", f"{index+1}/{len(rows)}  ↑ ↓  Enter select  Tab fill  Esc close"))
        return fragments

    @keys.add("up", filter=visible)
    @keys.add("down", filter=visible)
    def move(event):
        nonlocal index
        step = 1 if event.key_sequence[0].key == "down" else -1
        index = (index + step) % len(matches(field.text))

    @keys.add("escape", filter=visible, eager=True)
    def dismiss(event):
        nonlocal hidden
        hidden = True

    @keys.add("enter")
    @keys.add("tab", filter=visible)
    def accept(event):
        nonlocal hidden
        if visible():
            cmd = matches(field.text)[index][0]
            wants_input = cmd in ARGS
            field.text = cmd + (" " if wants_input else "")
            field.buffer.cursor_position = len(field.text)
            if wants_input or event.key_sequence[0].key == "c-i":
                hidden = True
                return
        elif hidden and field.text.startswith("/") and matches(field.text):
            # Escape dismisses the menu without accepting any highlighted item.
            if field.text not in COMMANDS and not field.text.startswith("/mode "):
                event.app.exit(result="")
                return
        field.buffer.append_to_history()
        event.app.exit(result=field.text.strip())

    @keys.add("c-c")
    def cancel(event):
        event.app.exit(exception=KeyboardInterrupt())

    @keys.add("c-d", filter=Condition(lambda: not field.text))
    def eof(event):
        event.app.exit(exception=EOFError())

    menu = ConditionalContainer(Window(FormattedTextControl(render), dont_extend_height=True),
                                filter=visible & ~is_done)
    app = Application(layout=Layout(HSplit([field, menu]), focused_element=field),
                      key_bindings=keys, full_screen=False, **io)
    app.ttimeoutlen = 0.1
    return app


def choose(title, rows):
    """Return the selected key, or None on Escape."""
    if not rows:
        return None
    from prompt_toolkit.shortcuts import choice
    keys = KeyBindings()

    @keys.add("escape", eager=True)
    def dismiss(event):
        event.app.exit(result=None)

    try:
        return choice(message=title, options=rows, key_bindings=keys, enable_interrupt=True,
                      interrupt_exception=KeyboardInterrupt)
    except (KeyboardInterrupt, EOFError):
        return None
