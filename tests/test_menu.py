from unittest.mock import Mock

import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from mitracode.menu import matches, menu_app, choose


@pytest.mark.parametrize("keys,result", [
    ("/\r", "/ask"), ("/\x1b[B\r", "/plan"), ("/\x1b[A\r", "/exit"),
    ("/ag\r", "/agent"), ("/m\x1b[B\r", "/model"),
    ("/mode\r", "/mode"), ("/mode a\x1b[B\r", "/mode agent"),
    ("/run p\r", "/run pytest"), ("/sea\rlogin\r", "/search login"),
    ("/pla\t explain\r", "/plan explain"), ("/resume abc\r", "/resume abc"),
    ("/ag\x1b\r", ""), ("ordinary / text\r", "ordinary / text"),
    ("/mcp docs lookup {}\r", "/mcp docs lookup {}"),
])
def test_keyboard(keys, result):
    with create_pipe_input() as pipe:
        pipe.send_text(keys)
        assert menu_app("test > ", input=pipe, output=DummyOutput()).run() == result


def test_search():
    assert set(dict(matches("/m"))) == {"/mode", "/model", "/mcp"}
    assert not matches("hello /")
    assert choose("empty", []) is None


def test_modes_and_sessions(monkeypatch):
    from mitracode import cli
    db = Mock()
    db.start.return_value = "one"
    db.list.return_value = [("two", "done", "yesterday")]
    monkeypatch.setattr(cli, "registry", lambda: db)
    monkeypatch.setattr(cli, "configure", lambda: Mock(model="local"))
    inputs = iter(["/agent", "first", "/plan second", "/mode", "third", "/sessions", "fourth",
                   "/resume one", "/mode agent", "/ask", "fifth", "/exit"])
    monkeypatch.setattr(cli, "menu_app", lambda *_: Mock(run=lambda: next(inputs)))
    selections = iter(["agent", "two"])
    monkeypatch.setattr(cli, "choose", lambda *_: next(selections))
    calls = []
    monkeypatch.setattr(cli, "run", lambda *a: calls.append((a[2], a[4], a[5])))
    cli.interactive()
    assert calls == [("one", "agent", "first"), ("one", "plan", "second"),
                     ("one", "agent", "third"), ("two", "ask", "fourth"), ("one", "ask", "fifth")]
