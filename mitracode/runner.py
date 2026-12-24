"""Fixed commands only. The networked dependency job receives no project files."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

IMAGE = "python:3.12-slim"
COMMANDS = {
    "unittest": ["-m", "unittest", "discover"],
    "pytest": ["-m", "pytest", "-q", "-p", "no:cacheprovider"],
    "behave": ["-m", "behave", "--no-color"],
    "compile": ["-m", "compileall", "-q", "."],
}
BOOT = """
import json, os, pathlib, sys
os.chdir('/work')
for name, text in json.load(sys.stdin).items():
    path = pathlib.Path(name)
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(text.encode())
os.environ['PYTHONPATH'] = '/deps/packages'
os.execv(sys.executable,[sys.executable,'-B',*sys.argv[1:]])
"""


def dependencies(files, command, extra=()):
    if command not in COMMANDS:
        raise PermissionError("Unknown command")
    packages = list(extra)
    for line in files.get("requirements.txt", "").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            packages.append(line)
    if command in ("pytest", "behave") and not any(
            re.split("[<>=!~]", x)[0].lower() == command for x in packages):
        packages.append(command)
    if len(packages) > 50 or any(not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}(?:(?:==|>=|<=|~=|<|>|!=)[0-9][0-9a-zA-Z.]{0,39})?", p)
            for p in packages):
        raise PermissionError("Only simple package names and single version constraints are supported")
    return tuple(dict.fromkeys(packages))


def environment():
    env = {"PATH": "/usr/bin:/usr/local/bin"}
    if os.name == "nt":
        for key in ("SystemRoot", "USERPROFILE", "LOCALAPPDATA", "TEMP", "TMP"):
            if key in os.environ:
                env[key] = os.environ[key]
    return env


def invoke(args, timeout, payload=None):
    with tempfile.TemporaryFile() as log:
        result = subprocess.run(args, env=environment(), input=payload or b"", stdout=log,
                                stderr=subprocess.STDOUT, timeout=timeout, check=False)
        log.seek(0)
        return result.returncode, log.read(12000).decode(errors="replace")


def execute(files, command, packages, clean):
    if command not in COMMANDS:
        raise PermissionError("Command not allowed")
    packages = dependencies({}, "unittest", packages)
    docker = docker_path()
    if not docker:
        raise RuntimeError("Docker unavailable. No tests run.")
    name = "mitracode-" + uuid.uuid4().hex
    common = [docker, "run", "--rm", "--name", name, "--pull=never", "--read-only",
              "--cap-drop=ALL", "--security-opt=no-new-privileges", "--pids-limit=48",
              "--memory=512m", "--cpus=1", "--user=65534:65534", "--log-driver=none"]
    try:
        mounts = []
        if packages:
            setup = common + ["--mount", "type=volume,src=" + name + ",dst=/tmp",
                              IMAGE, "timeout", "-k", "3", "120", "python", "-I", "-m", "pip",
                              "--isolated", "install", "--disable-pip-version-check", "--no-cache-dir",
                              "--only-binary=:all:", "--target=/tmp/packages", *packages]
            code, log = invoke(setup, 135)
            if code:
                raise RuntimeError("Dependency setup failed: " + clean(log))
            mounts = ["--mount", "type=volume,src=" + name + ",dst=/deps,readonly"]
        args = common + ["-i", "--network=none", "--tmpfs=/work:rw,mode=1777,size=64m",
                         "--tmpfs=/tmp:rw,mode=1777,size=64m", *mounts, IMAGE,
                         "timeout", "-k", "2", "45", "python", "-I", "-B", "-c", BOOT,
                         *COMMANDS[command]]
        code, log = invoke(args, 55, json.dumps(files).encode())
        return {"command": command, "exit": code, "output": clean(log)}
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        invoke([docker, "rm", "-f", name], 15)
        raise
    finally:
        if packages:
            invoke([docker, "volume", "rm", name], 15)


def docker_path():
    docker = (str(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) /
                  "Docker/Docker/resources/bin/docker.exe") if os.name == "nt"
              else shutil.which("docker", path="/usr/bin:/usr/local/bin"))
    if not docker or (os.name == "nt" and not Path(docker).is_file()):
        return None
    return docker
