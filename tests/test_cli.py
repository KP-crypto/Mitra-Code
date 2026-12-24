import pytest
from typer.testing import CliRunner

from mitracode import __version__, cli

runner = CliRunner()


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "HOME", tmp_path / "home")
    monkeypatch.chdir(tmp_path)


def test_version():
    result = runner.invoke(cli.app, ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == f"mitracode {__version__}"


@pytest.mark.parametrize("command", ["history", "export", "delete", "resume"])
def test_unknown_session_is_friendly(command):
    result = runner.invoke(cli.app, [command, "nope123"])
    assert result.exit_code == 1
    assert "Unknown session 'nope123' for this workspace" in result.output
    assert "Traceback" not in result.output


def test_delete_without_terminal_explains():
    sid = cli.registry().start()
    result = runner.invoke(cli.app, ["delete", sid])
    assert result.exit_code == 1
    assert "Nothing deleted" in result.output
    assert "interactive terminal" in result.output
    # Session still exists.
    cli.registry().check(sid)
