"""Evaluator: the evaluate command plus its script, and how that command becomes shell.

Its id keys every stored score, so the recipe must not change: sha256 of the evaluate command with
run_vars filled, then NUL and the script's bytes; first 16 hex.
"""

from __future__ import annotations

import hashlib
import os
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from june_fit.fit_spec import FitSpec, protect_shell_expansions

if TYPE_CHECKING:
    from june_fit.trial_dir import JobDir

# Leading bytes of native executables (ELF, Mach-O, PE): interpreters, never the evaluator script.
NATIVE_EXECUTABLE_MAGICS = (b"\x7fELF", b"\xfe\xed\xfa", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"MZ")
SHELL_REDIRECTS = frozenset("<>")


def quote_values(variables: dict[str, Any]) -> dict[str, str]:
    """Each value as a shell-quoted string, ready to fill a {name} placeholder."""
    return {name: shlex.quote(str(value)) for name, value in variables.items()}


@dataclass(frozen=True)
class Evaluator:
    """Identifies the evaluator: its command with run_vars filled in, plus the bytes of its script.

    Built-ins (trial_dir, result_path, ...) stay as placeholders in the id, as they differ per Trial;
    a run_var value it uses (`--data {data_dir}`) counts like a path written into the command.
    The script is the first word naming a file under workdir, read through any symlink. A native
    executable that resolves outside workdir is an interpreter (.venv/bin/python) and is passed over;
    paths outside workdir (/opt/venv/bin/python), uv and placeholders never count. Only that one file
    is read, so the contents of data files and logs it names (`--data obs.parquet >> eval.log`) do not
    change the id.
    """

    spec: FitSpec
    id: str

    @classmethod
    def of(cls, spec: FitSpec) -> Evaluator:
        """Snapshot the id from the spec and the script as they are now."""
        id_command = _fill_run_vars(spec.evaluate, spec.run_vars)
        script = _find_script(spec.paths.workdir.resolve(), id_command)
        return cls(spec, _evaluator_id(id_command, None if script is None else script.read_bytes()))

    @property
    def id_command(self) -> str:
        """The evaluate command as the id hashes it: run_vars filled, built-ins left as {name}."""
        return _fill_run_vars(self.spec.evaluate, self.spec.run_vars)

    @property
    def script(self) -> Path | None:
        """The evaluator script the id hashes, as the command names it (any symlink kept, so a copy
        made when the job runs follows the link as it is then); None if the command names none."""
        return _find_script(self.spec.paths.workdir.resolve(), self.id_command)

    def command(self, builtins: dict[str, Any]) -> str:
        """The evaluate command with run_vars and built-ins filled, shell-quoted."""
        variables = quote_values({**self.spec.run_vars, **builtins})
        return protect_shell_expansions(self.spec.evaluate).format(**variables)


def recorded_evaluator_id(job_dir: JobDir) -> str | None:
    """The id of the Evaluator a job ran, from the files it recorded; None if it recorded none (older june-fit)."""
    try:
        id_command = job_dir.evaluator_command.read_text()
    except FileNotFoundError:
        return None
    try:
        script_bytes = job_dir.evaluator_script.read_bytes()
    except FileNotFoundError:
        script_bytes = None
    return _evaluator_id(id_command, script_bytes)


def _evaluator_id(id_command: str, script_bytes: bytes | None) -> str:
    digest = hashlib.sha256(id_command.encode())
    if script_bytes is not None:
        digest.update(b"\0" + script_bytes)
    return digest.hexdigest()[:16]


class _KeepPlaceholders(dict):
    def __missing__(self, name: str) -> str:
        return "{" + name + "}"


def _fill_run_vars(command: str, run_vars: dict[str, Any]) -> str:
    """Fill only run_var placeholders; built-ins are left as {name}."""
    return protect_shell_expansions(command).format_map(_KeepPlaceholders(quote_values(run_vars)))


def _find_script(workdir: Path, evaluate: str) -> Path | None:
    lexer = shlex.shlex(evaluate, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    after_redirect = False
    for token in lexer:
        if set(token) <= set("();<>|&"):
            after_redirect = bool(set(token) & SHELL_REDIRECTS)
            continue
        if after_redirect or "{" in token:
            after_redirect = False
            continue
        named = workdir / token
        if not Path(os.path.normpath(named)).is_relative_to(workdir) or not named.is_file():
            continue
        target = named.resolve()
        if not target.is_relative_to(workdir) and _is_native_executable(target):
            continue
        return named
    return None


def _is_native_executable(path: Path) -> bool:
    with path.open("rb") as file:
        return file.read(4).startswith(NATIVE_EXECUTABLE_MAGICS)
