"""
A.C.E File Sandbox
Confines all agent file I/O to a single workspace directory, so the Coding
and Research agents -- and anything built on top of them later -- can never
read or write outside an explicitly approved area. Enforced once here, used
everywhere (Security Agent's write_workspace_file() wraps this for writes).
"""
import logging
from pathlib import Path

logger = logging.getLogger("ace.security.file_sandbox")


class SecurityViolation(Exception):
    """Raised when an agent attempts to access a path outside the sandbox, or content fails a safety check."""


class FileSandbox:
    def __init__(self, root: str = "workspace"):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def resolve(self, relative_path: str) -> Path:
        candidate = (self.root / relative_path).resolve()
        if not candidate.is_relative_to(self.root):
            logger.warning("Blocked path escape attempt: %s", relative_path)
            raise SecurityViolation(
                f"Path '{relative_path}' resolves outside the workspace sandbox ({self.root})."
            )
        return candidate

    def write_text(self, relative_path: str, content: str) -> Path:
        path = self.resolve(relative_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        logger.info("Wrote %d bytes to %s", len(content), path)
        return path

    def read_text(self, relative_path: str) -> str:
        path = self.resolve(relative_path)
        if not path.exists():
            raise FileNotFoundError(f"'{relative_path}' not found in workspace ({self.root}).")
        return path.read_text(encoding="utf-8")

    def list_files(self) -> list:
        return [str(p.relative_to(self.root)) for p in self.root.rglob("*") if p.is_file()]
