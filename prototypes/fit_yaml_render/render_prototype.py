"""PROTOTYPE (throwaway): fit.yaml loading + `render` for june_fit.

Answers ticket "Prototype fit.yaml and render". Not production code.

    python render_prototype.py demo                  # walk through every case
    python render_prototype.py render --out DIR [--set name=value ...]
"""

import argparse
import shutil
import string
import sys
from pathlib import Path

import jinja2
import jinja2.meta
import jinja2.nodes as nodes
import yaml

HERE = Path(__file__).parent
BUILT_INS = {"config_dir", "trial_dir", "seed"}          # always available in templates
RUN_ONLY_BUILT_INS = {"trial_id"}                        # extra names for run/evaluate commands
ALLOWED_FILTERS = {"round", "float", "int", "abs"}
ALLOWED_NODES = (
    nodes.Template, nodes.Output, nodes.TemplateData, nodes.Name, nodes.Const,
    nodes.Add, nodes.Sub, nodes.Mul, nodes.Div, nodes.FloorDiv, nodes.Mod, nodes.Pow,
    nodes.Neg, nodes.Pos, nodes.Filter,
)


class SpecError(Exception):
    pass


# ---------- fit.yaml ----------

def load_spec(fit_path):
    spec = yaml.safe_load(Path(fit_path).read_text())
    errors = []
    for name, param in spec["params"].items():
        if not name.isidentifier():
            errors.append(f"param {name!r}: not a valid identifier")
        if name in BUILT_INS | RUN_ONLY_BUILT_INS:
            errors.append(f"param {name!r}: clashes with built-in")
        lower, upper = param["bounds"]
        if not lower < upper:
            errors.append(f"param {name!r}: bounds not increasing")
        if param.get("scale", "linear") not in ("linear", "log"):
            errors.append(f"param {name!r}: scale must be linear|log")
        if param.get("scale") == "log" and lower <= 0:
            errors.append(f"param {name!r}: log scale needs lower bound > 0")
        if not lower <= param["initial"] <= upper:
            errors.append(f"param {name!r}: initial {param['initial']} outside {param['bounds']}")
    for key in ("run", "evaluate"):
        allowed = BUILT_INS | RUN_ONLY_BUILT_INS | set(spec.get("run_vars", {}))
        used = {field for _, field, _, _ in string.Formatter().parse(spec[key]) if field}
        if unknown := used - allowed:
            errors.append(f"{key}: unknown placeholder(s) {sorted(unknown)}; allowed {sorted(allowed)}")
    if errors:
        raise SpecError("\n  ".join(["fit.yaml invalid:", *errors]))
    spec["templates"] = (Path(fit_path).parent / spec["templates"]).resolve()
    return spec


# ---------- template scan ----------

def check_policy(tree, relative_path):
    """Arithmetic-only: reject any Jinja node outside the whitelist."""
    problems = []
    for node in [tree, *tree.find_all(nodes.Node)]:
        if not isinstance(node, ALLOWED_NODES):
            problems.append(f"{relative_path}:{node.lineno}: {type(node).__name__} not allowed")
        elif isinstance(node, nodes.Filter) and node.name not in ALLOWED_FILTERS:
            problems.append(f"{relative_path}:{node.lineno}: filter '{node.name}' not allowed")
    return problems


def scan_templates(environment, template_dir):
    """Return {relative_path: source or None for binary}, names used, problems."""
    sources, used, problems = {}, set(), []
    for path in sorted(p for p in template_dir.rglob("*") if p.is_file()):
        relative_path = path.relative_to(template_dir)
        try:
            source = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            sources[relative_path] = None                # binary: copied verbatim
            continue
        try:
            tree = environment.parse(source)
        except jinja2.TemplateSyntaxError as error:
            problems.append(f"{relative_path}:{error.lineno}: syntax: {error.message}")
            continue
        problems += check_policy(tree, relative_path)
        used |= jinja2.meta.find_undeclared_variables(tree)
        sources[relative_path] = source
    return sources, used, problems


# ---------- render ----------

def render(spec, out_dir, values=None, seed=None, trial_id="base"):
    out_dir = Path(out_dir).resolve()
    values = {name: p["initial"] for name, p in spec["params"].items()} | (values or {})
    for name, value in values.items():
        lower, upper = spec["params"][name]["bounds"]
        if not lower <= value <= upper:
            raise SpecError(f"value {name}={value} outside bounds {[lower, upper]}")

    environment = jinja2.Environment(
        undefined=jinja2.StrictUndefined, keep_trailing_newline=True, autoescape=False
    )
    sources, used, problems = scan_templates(environment, spec["templates"])
    declared = set(spec["params"])
    if undeclared := used - declared - BUILT_INS:
        problems.append(f"used but undeclared: {sorted(undeclared)}")
    if unused := declared - used:
        problems.append(f"declared but unused: {sorted(unused)}")
    if problems:
        raise SpecError("\n  ".join(["templates invalid:", *problems]))

    config_dir = out_dir / "config"
    context = values | {
        "config_dir": str(config_dir),
        "trial_dir": str(out_dir),
        "seed": seed if seed is not None else spec["seed"]["value"],
    }
    for relative_path, source in sources.items():
        target = config_dir / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        if source is None:
            shutil.copy2(spec["templates"] / relative_path, target)
            continue
        text = environment.from_string(source).render(context)
        if target.suffix in (".yaml", ".yml"):
            yaml.safe_load(text)                         # rendered YAML must parse
        target.write_text(text)

    command_names = context | {"trial_id": trial_id} | spec.get("run_vars", {})
    commands = {key: spec[key].format(**command_names) for key in ("run", "evaluate")}
    return config_dir, commands


# ---------- demo ----------

def show_tree(config_dir):
    for path in sorted(config_dir.rglob("*")):
        if path.is_file():
            print(f"  --- {path.relative_to(config_dir.parent)}")
            try:
                print("    " + path.read_text().rstrip().replace("\n", "\n    "))
            except UnicodeDecodeError:
                print(f"    <binary, {path.stat().st_size} bytes, copied verbatim>")


def run_case(title, mutate=None, spec_mutate=None, values=None):
    print(f"\n========== {title}")
    scratch = HERE / "_scratch_PROTOTYPE_wipe_me"
    shutil.rmtree(scratch, ignore_errors=True)
    shutil.copytree(HERE, scratch / "fit", ignore=shutil.ignore_patterns("_scratch*", "*.py"))
    if mutate:
        mutate(scratch / "fit" / "templates")
    fit_path = scratch / "fit" / "fit.yaml"
    if spec_mutate:
        raw = yaml.safe_load(fit_path.read_text())
        spec_mutate(raw)
        fit_path.write_text(yaml.safe_dump(raw, sort_keys=False))
    try:
        spec = load_spec(fit_path)
        config_dir, commands = render(spec, scratch / "trial_0007", values=values, trial_id="0007")
        print("OK")
        show_tree(config_dir)
        for key, command in commands.items():
            print(f"  {key}: {command}")
    except (SpecError, jinja2.UndefinedError, yaml.YAMLError) as error:
        print(f"REJECTED ({type(error).__name__}):\n  {error}")


def append(file_name, text):
    def mutate(template_dir):
        with open(template_dir / file_name, "a") as handle:
            handle.write(text)
    return mutate


def demo():
    run_case("1. render with initial values")
    run_case("2. render with trial values", values={"infectiousness_scale": 25.0, "seed_multiplier": 3.3})
    run_case("3. used but undeclared", append("disease.yaml", "  recovery: {{ recovery_rate }}\n"))
    run_case("4. declared but unused",
             spec_mutate=lambda s: s["params"].update(
                 {"unused_knob": {"bounds": [0, 1], "scale": "linear", "initial": 0.5}}))
    run_case("5. loop rejected by AST check",
             append("infection_seeds.csv", "{% for i in range(3) %}x,{{ i }}\n{% endfor %}"))
    run_case("6. conditional expression rejected",
             append("disease.yaml", "  x: {{ 1 if infectiousness_scale > 30 else 0 }}\n"))
    run_case("7. disallowed filter rejected", append("disease.yaml", "  y: {{ infectiousness_scale | upper }}\n"))
    run_case("8. include rejected", append("disease.yaml", "{% include 'contact_matrices.yaml' %}\n"))
    run_case("9. log scale with lower bound 0",
             spec_mutate=lambda s: s["params"]["seed_multiplier"].update({"bounds": [0, 10]}))
    run_case("10. unknown run command placeholder",
             spec_mutate=lambda s: s.update({"run": s["run"] + " --nodes {nodes}"}))
    run_case("11. rendered YAML broken",
             append("disease.yaml", "  bad: {{ infectiousness_scale }}: oops\n"))
    run_case("12. value out of bounds", values={"infectiousness_scale": 99.0})
    shutil.rmtree(HERE / "_scratch_PROTOTYPE_wipe_me", ignore_errors=True)


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("demo")
    render_parser = sub.add_parser("render")
    render_parser.add_argument("--fit", default=HERE / "fit.yaml")
    render_parser.add_argument("--out", required=True)
    render_parser.add_argument("--set", action="append", default=[])
    arguments = parser.parse_args()
    if arguments.command == "demo":
        demo()
        return
    values = {key: float(value) for key, value in (item.split("=") for item in arguments.set)}
    try:
        config_dir, commands = render(load_spec(arguments.fit), arguments.out, values)
    except SpecError as error:
        sys.exit(str(error))
    show_tree(config_dir)
    print(commands)


if __name__ == "__main__":
    main()
