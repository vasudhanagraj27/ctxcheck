"""Copy one commit's definitions into an empty directory, leaving the working copy alone."""

import subprocess
from pathlib import Path, PurePosixPath

from ctxcheck.model.config import INTENT_FILE, POLICY_FILE
from ctxcheck.model.errors import DefinitionError, Problem
from ctxcheck.model.loader import DIRECTORIES
from ctxcheck.model.yamlsource import MAX_FILE_BYTES, MAX_FILES

ROOT_FILES = (POLICY_FILE, INTENT_FILE)


def _fail(where: str, message: str) -> DefinitionError:
    return DefinitionError([Problem(where, 1, message)])


def _git(repository: Path, *args: str) -> bytes:
    try:
        done = subprocess.run(
            ["git", "-C", str(repository), *args], capture_output=True, check=True, timeout=60
        )
    except (subprocess.SubprocessError, OSError) as error:
        raise _fail(".", f"git {args[0]} failed") from error
    return done.stdout


def resolve(repository: Path, ref: str) -> str:
    """The exact commit a branch, tag or hash points to."""
    try:
        out = _git(repository, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
    except DefinitionError as error:
        raise _fail(".", f"unknown commit or branch '{ref}'") from error
    return out.decode().strip()


def export(repository: Path, commit: str, project_path: str, target: Path) -> None:
    """Write the definition files of `project_path` at `commit` under `target`."""
    base = PurePosixPath(project_path)
    if base.is_absolute() or ".." in base.parts:
        raise _fail(project_path, "must be a folder inside the repository")
    folders = [str(base / name) for name in (*DIRECTORIES, *ROOT_FILES)]
    listing = _git(repository, "ls-tree", "-r", "-z", "--full-tree", commit, "--", *folders)
    entries = [e for e in listing.decode("utf-8", "surrogateescape").split("\0") if e]
    if len(entries) > MAX_FILES:
        raise _fail(project_path, f"more than {MAX_FILES} definition files")
    for name in DIRECTORIES:
        (target / name).mkdir(parents=True, exist_ok=True)
    for entry in entries:
        meta, path = entry.split("\t", 1)
        mode, kind, blob = meta.split()
        relative = PurePosixPath(path).relative_to(base)
        # Only plain files directly inside a definitions folder, plus the two named files.
        in_folder = len(relative.parts) == 2 and relative.suffix in (".yml", ".yaml")
        if not in_folder and str(relative) not in ROOT_FILES:
            continue
        if kind != "blob" or mode == "120000":
            raise _fail(path, "must be a regular file, not a link")
        if int(_git(repository, "cat-file", "-s", blob)) > MAX_FILE_BYTES:
            raise _fail(path, f"is larger than {MAX_FILE_BYTES} bytes")
        (target / relative).write_bytes(_git(repository, "cat-file", "blob", blob))
