"""FitPaths: where a fit's template dir, workdir and trial_root are, and how they may relate.

trial_root is owned by the fit: only the fit writes there, and user files never live in it.
The template dir is hashed into the spec, so nothing the fit or its commands write may land in it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class FitPaths:
    template_dir: Path
    workdir: Path
    trial_root: Path

    @classmethod
    def from_raw(cls, base: Path, raw: dict[str, Any]) -> tuple[FitPaths, list[str]]:
        """Resolve the paths in fit.yaml against base (the fit file's dir) and check their layout.

        Without a templates key the template dir is unknown, so the layout is not checked.
        """
        paths = cls(
            template_dir=(base / str(raw.get("templates", ""))).resolve(),
            workdir=(base / str(raw.get("workdir", "."))).resolve(),
            trial_root=(base / str(raw.get("trial_root", "trials"))).resolve(),
        )
        return paths, paths.layout_problems() if "templates" in raw else []

    def layout_problems(self) -> list[str]:
        """Refused layouts: trial_root and template dir nested either way (equal reported once), or workdir inside either."""
        problems = []
        if self.trial_root.is_relative_to(self.template_dir):
            problems.append(
                f"trial_root {self.trial_root} is inside the template dir {self.template_dir}; "
                "the fit would write into the templates"
            )
        if self.template_dir != self.trial_root and self.template_dir.is_relative_to(self.trial_root):
            problems.append(
                f"template dir {self.template_dir} is inside trial_root {self.trial_root}; "
                "trial_root is owned by the fit, keep them separate"
            )
        if self.workdir.is_relative_to(self.template_dir):
            problems.append(
                f"workdir {self.workdir} is inside the template dir {self.template_dir}; "
                "commands run there and would change the templates"
            )
        if self.workdir.is_relative_to(self.trial_root):
            problems.append(
                f"workdir {self.workdir} is inside trial_root {self.trial_root}; trial_root is owned by the fit"
            )
        return problems

    def write_refusal(self, out_dir: Path, fit_owned: bool) -> str | None:
        """Why out_dir may not be written: inside the template dir, or inside trial_root unless fit_owned."""
        out_dir = Path(out_dir).resolve()
        if out_dir.is_relative_to(self.template_dir):
            return f"refusing to write {out_dir}: it is inside the template dir {self.template_dir}"
        if not fit_owned and out_dir.is_relative_to(self.trial_root):
            return f"refusing to write {out_dir}: it is inside trial_root {self.trial_root}, which the fit owns"
        return None
