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
NODE_IMAGE = "node:22-slim"
IMAGES = {"unittest": IMAGE, "pytest": IMAGE, "behave": IMAGE, "compile": IMAGE,
          "node": NODE_IMAGE, "java": "eclipse-temurin:21-jdk",
          "go": "golang:1.23", "rust": "rust:1.83-slim",
          "c": "gcc:14", "cpp": "gcc:14"}
# extension -> runner; extensions absent here have no test runner
RUNNER_BY_EXT = {".py": "unittest", ".feature": "behave", ".js": "node",
                 ".ts": "node", ".java": "java", ".go": "go", ".rs": "rust",
                 ".c": "c", ".h": "c", ".cpp": "cpp"}
NO_RUNNER_EXT = {".sql", ".html", ".css", ".md", ".rst", ".txt", ".toml", ".json"}


def runner_for_files(files):
    """Pick a runner from project files, or explain why none applies."""
    exts = {Path(name).suffix.lower() for name in files}
    for ext in (".go", ".rs", ".java", ".cpp", ".c", ".js", ".ts", ".feature", ".py"):
        if ext in exts:
            return RUNNER_BY_EXT[ext]
    known = sorted(exts & NO_RUNNER_EXT)
    if known:
        raise RuntimeError("No test runner for " + ", ".join(known) +
                           " files. MitraCode can create and review them, "
                           "but cannot execute tests for this language yet.")
    raise RuntimeError("No test runner for this project language yet.")
COMMANDS = {
    "unittest": ["-m", "unittest", "discover"],
    "pytest": ["-m", "pytest", "-q", "-p", "no:cacheprovider"],
    "behave": ["-m", "behave", "--no-color"],
    "compile": ["-m", "compileall", "-q", "."],
    "node": ["--test"],
    "java": ["sh", "-c", "javac $(find . -name '*.java') && java -ea Main"],
    "go": ["go", "test", "./..."],
    "rust": ["cargo", "test", "--offline"],
    "c": ["sh", "-c", "gcc -std=c11 -Wall -o /tmp/test_runner *.c -lm && /tmp/test_runner"],
    "cpp": ["sh", "-c", "g++ -std=c++17 -Wall -o /tmp/test_runner *.cpp && /tmp/test_runner"],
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

NODE_BOOT = """
const fs = require('fs'), path = require('path');
let data = '';
process.stdin.on('data', c => data += c).on('end', () => {
  for (const [name, text] of Object.entries(JSON.parse(data))) {
    fs.mkdirSync(path.dirname('/work/' + name), {recursive: true});
    fs.writeFileSync('/work/' + name, text);
  }
  process.chdir('/work');
  const {spawnSync} = require('child_process');
  const r = spawnSync(process.execPath, process.argv.slice(1), {stdio: 'inherit'});
  process.exit(r.status === null ? 1 : r.status);
});
"""

def dependencies(files, command, extra=()):
    if command not in COMMANDS:
        raise PermissionError("No test runner named " + str(command) + ". Available: " + ", ".join(sorted(COMMANDS)))
    if command not in ("unittest", "pytest", "behave", "compile"):
        if extra:
            raise PermissionError(command + " runner uses only the language "
                                  "standard library; packages are not installed")
        return ()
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
        raise PermissionError("No test runner named " + str(command) + ". Available: " + ", ".join(sorted(COMMANDS)))
    packages = dependencies({}, command, packages)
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
        if command in ("java", "go", "rust", "c", "cpp"):
            args = common + ["-i", "--network=none", "--tmpfs=/work:rw,mode=1777,size=64m",
                             "--tmpfs=/tmp:rw,mode=1777,size=64m", IMAGES[command],
                             "timeout", "-k", "2", "120", "sh", "-c",
                             "mkdir -p /work && tar -x -C /work && cd /work && exec \"$@\"",
                             "mitracode", *COMMANDS[command]]
            code, log = invoke(args, 135, tar_payload(files))
            return {"command": command, "exit": code, "output": clean(log)}
        if command == "node":
            args = common + ["-i", "--network=none", "--tmpfs=/work:rw,mode=1777,size=64m",
                             "--tmpfs=/tmp:rw,mode=1777,size=64m", NODE_IMAGE,
                             "timeout", "-k", "2", "45", "node", "-e", NODE_BOOT,
                             *COMMANDS[command]]
        else:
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


def tar_payload(files):
    import io
    import tarfile
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def docker_path():
    docker = (str(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) /
                  "Docker/Docker/resources/bin/docker.exe") if os.name == "nt"
              else shutil.which("docker", path="/usr/bin:/usr/local/bin"))
    if not docker or (os.name == "nt" and not Path(docker).is_file()):
        return None
    return docker
