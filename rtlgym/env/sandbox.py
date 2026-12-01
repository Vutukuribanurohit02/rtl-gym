"""Per-episode sandboxes. The agent never gets a shell: the env runs a fixed set of
commands (visible sim, static checks) inside the sandbox on its behalf.

LocalSandbox  - temp-dir copy of the task workspace, commands via subprocess.
                For development/CI; it isolates files, not processes.
DockerSandbox - a fresh container per episode (no network, CPU/mem/pid limits).
                Only the copied workspace is mounted; hidden/ never is.
"""
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from ..harness import ROOT

IMAGE = os.environ.get("RTLGYM_IMAGE", "rtlgym-sandbox:latest")
OUT_LIMIT = 6000


def _clip(s: str) -> str:
    return s if len(s) <= OUT_LIMIT else s[:OUT_LIMIT // 2] + "\n...[truncated]...\n" + s[-OUT_LIMIT // 2:]


class PathEscape(Exception):
    pass


class LocalSandbox:
    def __init__(self, workspace: Path):
        self.root = Path(tempfile.mkdtemp(prefix="rtlgym_ep_")).resolve()
        shutil.copytree(workspace, self.root, dirs_exist_ok=True)

    def resolve(self, rel: str) -> Path:
        p = (self.root / rel).resolve()
        if rel.startswith("/") or (p != self.root and self.root not in p.parents):
            raise PathEscape(rel)
        return p

    def read(self, rel):
        return self.resolve(rel).read_text()

    def write(self, rel, text):
        p = self.resolve(rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def list(self):
        return sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*") if p.is_file())

    def exec(self, cmd: str, timeout=120):
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        try:
            p = subprocess.run(["sh", "-c", cmd], cwd=self.root, capture_output=True, text=True,
                               timeout=timeout, env=env)
            return p.returncode, _clip(p.stdout + p.stderr)
        except subprocess.TimeoutExpired:
            return -1, f"TIMEOUT after {timeout}s"

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)


class DockerSandbox(LocalSandbox):
    """Same file API (files live in a host temp dir bind-mounted at /work);
    commands run inside an isolated container."""

    def __init__(self, workspace: Path):
        super().__init__(workspace)
        self.name = f"rtlgym-{uuid.uuid4().hex[:10]}"
        cmd = ["docker", "run", "-d", "--rm", "--name", self.name, "--network", "none",
               "--memory", "2g", "--cpus", "2", "--pids-limit", "256",
               "-v", f"{self.root}:/work", "-w", "/work", IMAGE, "sleep", "infinity"]
        p = subprocess.run(cmd, capture_output=True, text=True)
        if p.returncode != 0:
            shutil.rmtree(self.root, ignore_errors=True)
            raise RuntimeError(f"docker run failed: {p.stderr.strip()}")

    def exec(self, cmd: str, timeout=120):
        try:
            p = subprocess.run(["docker", "exec", self.name, "sh", "-c", cmd],
                               capture_output=True, text=True, timeout=timeout)
            return p.returncode, _clip(p.stdout + p.stderr)
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "exec", self.name, "pkill", "-f", "vvp|yosys"], capture_output=True)
            return -1, f"TIMEOUT after {timeout}s"

    def close(self):
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True)
        super().close()


def make_sandbox(backend: str, workspace: Path):
    return {"local": LocalSandbox, "docker": DockerSandbox}[backend](workspace)
