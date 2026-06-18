from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import string
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any


CONFIG_PATH = Path.home() / ".config" / "bootstrapbot" / "config.toml"
DEFAULT_PROJECTS_DIR = Path.home() / "Projects"
DEFAULT_AUDIO_DEPS_DIR = Path.home() / "Developer" / "AudioDeps"
TEMPLATE_EXTENSION = ".tmpl"
SUPPORTED_TEMPLATES = ["juce-plugin", "tracktion-sandbox"]


@dataclass(frozen=True)
class NewProjectOptions:
    template: str
    name: str
    output_dir: Path
    force: bool
    dry_run: bool
    init_git: bool
    open_editor: bool
    juce_dir: Path
    company: str
    author: str
    bundle_prefix: str
    manufacturer_code: str
    plugin_kind: str
    plugin_formats: list[str]


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "new":
            return handle_new(args)
        if args.command == "config":
            return handle_config(args)
        if args.command == "doctor":
            return handle_doctor(args)
    except BootstrapError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    parser.print_help()
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bb",
        description="Create project skeletons from personal templates.",
    )
    subparsers = parser.add_subparsers(dest="command")

    new_parser = subparsers.add_parser("new", help="create a new project")
    new_parser.add_argument("template", choices=SUPPORTED_TEMPLATES)
    new_parser.add_argument("name")
    new_parser.add_argument(
        "--output-dir",
        type=Path,
        help="parent directory where the project folder will be created",
    )
    new_parser.add_argument(
        "--default-dir",
        action="store_true",
        help="create the project under the configured projects_dir",
    )
    new_parser.add_argument("--juce-dir", type=Path, help="path to a shared JUCE checkout")
    new_parser.add_argument("--company", help="plugin company/manufacturer name")
    new_parser.add_argument("--author", help="author name for README metadata")
    new_parser.add_argument("--bundle-prefix", help="reverse-DNS bundle prefix")
    new_parser.add_argument("--manufacturer-code", help="four-character JUCE manufacturer code")
    new_parser.add_argument(
        "--type",
        choices=["effect", "instrument"],
        default=None,
        help="plugin type",
    )
    new_parser.add_argument(
        "--formats",
        help="comma-separated plugin formats, e.g. VST3,AU,Standalone",
    )
    new_parser.add_argument("--force", action="store_true", help="allow writing into an existing empty project directory")
    new_parser.add_argument("--dry-run", action="store_true", help="show what would be created without writing files")
    new_parser.add_argument("--no-git", action="store_true", help="skip git init in the generated project")
    new_parser.add_argument("--open", action="store_true", help="open the generated project in $EDITOR or code")

    config_parser = subparsers.add_parser("config", help="inspect configuration")
    config_subparsers = config_parser.add_subparsers(dest="config_command")
    config_subparsers.add_parser("path", help="print the config path")
    config_subparsers.add_parser("show", help="print the merged default config")

    doctor_parser = subparsers.add_parser("doctor", help="check local tooling and shared dependencies")
    doctor_parser.add_argument("--juce-dir", type=Path, help="path to a shared JUCE checkout")
    doctor_parser.add_argument("--tracktion-engine-dir", type=Path, help="path to a shared Tracktion Engine checkout")

    return parser


def handle_new(args: argparse.Namespace) -> int:
    config = load_config()
    options = resolve_new_project_options(args, config)
    validate_new_project_options(options)

    context = build_context(options)
    planned_files = list_template_outputs(options.template, context)

    if options.dry_run:
        print(f"Would create {options.template} project at {options.output_dir}")
        for file_path in planned_files:
            print(f"  {file_path}")
        return 0

    create_project(options, context)

    if options.init_git:
        init_git_repo(options.output_dir)
    if options.open_editor:
        open_project(options.output_dir)

    print(f"Created {options.template} project at {options.output_dir}")
    print("Next steps:")
    print(f"  cd {options.output_dir}")
    print("  ./build")
    if options.template == "juce-plugin":
        print("  ./run Standalone")
    else:
        print("  ./run")
    return 0


def handle_config(args: argparse.Namespace) -> int:
    if args.config_command == "path":
        print(CONFIG_PATH)
        return 0
    if args.config_command == "show":
        config = default_config()
        config.update(load_config())
        printable = {key: str(value) if isinstance(value, Path) else value for key, value in config.items()}
        print(json.dumps(printable, indent=2, sort_keys=True))
        return 0
    raise BootstrapError("expected a config subcommand: path or show")


def handle_doctor(args: argparse.Namespace) -> int:
    config = default_config()
    config.update(load_config())
    juce_dir = expand_path(args.juce_dir or config["juce_dir"])
    tracktion_engine_dir = expand_path(args.tracktion_engine_dir or config["tracktion_engine_dir"])

    checks = [
        check_executable("cmake", required=True),
        check_executable("ninja", required=True),
        check_executable("git", required=False),
        check_path("JUCE_DIR", juce_dir, juce_dir / "CMakeLists.txt", required=True),
        check_path(
            "TRACKTION_ENGINE_DIR",
            tracktion_engine_dir,
            tracktion_engine_dir / "CMakeLists.txt",
            required=True,
        ),
    ]

    for check in checks:
        marker = "ok" if check["ok"] else "missing"
        required = "required" if check["required"] else "optional"
        print(f"[{marker}] {check['name']} ({required})")
        if check["detail"]:
            print(f"    {check['detail']}")

    failed = [check for check in checks if check["required"] and not check["ok"]]
    if failed:
        print()
        print("Fix the missing required items, then run bb doctor again.")
        return 1
    return 0


def default_config() -> dict[str, Any]:
    return {
        "projects_dir": DEFAULT_PROJECTS_DIR,
        "audio_deps_dir": DEFAULT_AUDIO_DEPS_DIR,
        "author": os.environ.get("USER", "Unknown"),
        "company": "Your Company",
        "bundle_prefix": "com.example",
        "juce_dir": DEFAULT_AUDIO_DEPS_DIR / "JUCE",
        "tracktion_engine_dir": DEFAULT_AUDIO_DEPS_DIR / "tracktion_engine",
        "manufacturer_code": "Ycmp",
        "plugin_type": "effect",
        "plugin_formats": default_plugin_formats(),
    }


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        return {}
    try:
        with CONFIG_PATH.open("rb") as file:
            data = tomllib.load(file)
    except tomllib.TOMLDecodeError as exc:
        raise BootstrapError(f"could not parse {CONFIG_PATH}: {exc}") from exc

    path_keys = {"projects_dir", "audio_deps_dir", "juce_dir", "tracktion_engine_dir"}
    for key in path_keys.intersection(data):
        data[key] = expand_path(data[key])
    return data


def resolve_new_project_options(args: argparse.Namespace, config: dict[str, Any]) -> NewProjectOptions:
    values = default_config()
    values.update(config)

    output_dir = resolve_output_dir(args, values)
    project_name = output_dir.name if args.name == "." else args.name

    plugin_formats = parse_plugin_formats(args.formats) if args.formats else list(values["plugin_formats"])

    return NewProjectOptions(
        template=args.template,
        name=project_name,
        output_dir=output_dir,
        force=args.force,
        dry_run=args.dry_run,
        init_git=not args.no_git,
        open_editor=args.open,
        juce_dir=expand_path(args.juce_dir or values["juce_dir"]),
        company=args.company or values["company"],
        author=args.author or values["author"],
        bundle_prefix=args.bundle_prefix or values["bundle_prefix"],
        manufacturer_code=args.manufacturer_code or values["manufacturer_code"],
        plugin_kind=args.type or values["plugin_type"],
        plugin_formats=plugin_formats,
    )


def resolve_output_dir(args: argparse.Namespace, config: dict[str, Any]) -> Path:
    if args.output_dir and args.default_dir:
        raise BootstrapError("--output-dir and --default-dir cannot be used together")

    if args.name == ".":
        if args.output_dir or args.default_dir:
            raise BootstrapError("bb new <template> . cannot be combined with --output-dir or --default-dir")
        return Path.cwd().resolve()

    project_dir_name = sanitize_project_dir_name(args.name)
    if args.output_dir:
        output_parent = expand_path(args.output_dir)
    elif args.default_dir:
        output_parent = expand_path(config["projects_dir"])
    else:
        output_parent = Path.cwd().resolve()

    return output_parent / project_dir_name


def validate_new_project_options(options: NewProjectOptions) -> None:
    if options.template not in SUPPORTED_TEMPLATES:
        raise BootstrapError(f"unsupported template: {options.template}")
    if not is_safe_project_name(options.name):
        raise BootstrapError("project name must contain letters, numbers, spaces, underscores, or hyphens")
    if options.output_dir.exists() and any(options.output_dir.iterdir()) and not options.force:
        raise BootstrapError(f"{options.output_dir} already exists and is not empty")
    if options.template != "juce-plugin":
        return
    if len(options.manufacturer_code) != 4 or not options.manufacturer_code.isascii():
        raise BootstrapError("manufacturer code must be exactly four ASCII characters")
    if options.plugin_kind not in {"effect", "instrument"}:
        raise BootstrapError("plugin type must be effect or instrument")
    invalid_formats = sorted(set(options.plugin_formats) - {"VST3", "AU", "AUv3", "Standalone", "Unity"})
    if invalid_formats:
        raise BootstrapError(f"unsupported plugin format(s): {', '.join(invalid_formats)}")


def build_context(options: NewProjectOptions) -> dict[str, str]:
    identifiers = identifiers_for(options.name)
    is_instrument = options.plugin_kind == "instrument"
    plugin_code = make_four_char_code(identifiers["pascal_name"])
    formats = " ".join(options.plugin_formats)
    bundle_id = f"{options.bundle_prefix}.{identifiers['slug']}".lower()
    plugin_format_build_commands = "\n".join(f"./build {plugin_format}" for plugin_format in options.plugin_formats)
    plugin_format_case_pattern = "|".join(options.plugin_formats)
    plugin_format_usage = "|".join(["all", *options.plugin_formats])

    return {
        **identifiers,
        "author": options.author,
        "company": options.company,
        "bundle_prefix": options.bundle_prefix,
        "bundle_id": bundle_id,
        "manufacturer_code": options.manufacturer_code,
        "plugin_code": plugin_code,
        "plugin_formats": formats,
        "plugin_format_build_commands": plugin_format_build_commands,
        "plugin_format_case_pattern": plugin_format_case_pattern,
        "plugin_format_usage": plugin_format_usage,
        "juce_dir": str(options.juce_dir),
        "is_synth": cmake_bool(is_instrument),
        "needs_midi_input": cmake_bool(is_instrument),
        "plugin_kind": options.plugin_kind,
    }


def create_project(options: NewProjectOptions, context: dict[str, str]) -> None:
    options.output_dir.mkdir(parents=True, exist_ok=True)
    template_root = resources.files("bootstrapbot").joinpath("templates", options.template)

    for template_file in template_root.rglob("*"):
        if not template_file.is_file():
            continue
        relative = template_file.relative_to(template_root)
        rendered_relative = render_template_string(str(relative), context)
        if rendered_relative.endswith(TEMPLATE_EXTENSION):
            rendered_relative = rendered_relative[: -len(TEMPLATE_EXTENSION)]
        destination = options.output_dir / rendered_relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        content = template_file.read_text(encoding="utf-8")
        destination.write_text(render_template_string(content, context), encoding="utf-8")
        if destination.name in {"build", "run"}:
            destination.chmod(0o755)


def list_template_outputs(template: str, context: dict[str, str]) -> list[Path]:
    template_root = resources.files("bootstrapbot").joinpath("templates", template)
    outputs = []
    for template_file in template_root.rglob("*"):
        if template_file.is_file():
            relative = render_template_string(str(template_file.relative_to(template_root)), context)
            if relative.endswith(TEMPLATE_EXTENSION):
                relative = relative[: -len(TEMPLATE_EXTENSION)]
            outputs.append(Path(relative))
    return sorted(outputs)


def init_git_repo(project_dir: Path) -> None:
    if not shutil.which("git"):
        print("warning: git not found; skipped git init", file=sys.stderr)
        return
    subprocess.run(["git", "init"], cwd=project_dir, check=False, stdout=subprocess.DEVNULL)
    subprocess.run(["git", "add", "."], cwd=project_dir, check=False, stdout=subprocess.DEVNULL)
    subprocess.run(
        ["git", "commit", "-m", "Initial project scaffold"],
        cwd=project_dir,
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def open_project(project_dir: Path) -> None:
    editor = os.environ.get("EDITOR")
    command = [editor, str(project_dir)] if editor else ["code", str(project_dir)]
    if not shutil.which(command[0]):
        print(f"warning: {command[0]} not found; skipped opening project", file=sys.stderr)
        return
    subprocess.Popen(command)


def check_executable(name: str, required: bool) -> dict[str, Any]:
    path = shutil.which(name)
    return {
        "name": name,
        "ok": path is not None,
        "required": required,
        "detail": path or f"{name} is not on PATH",
    }


def check_path(name: str, path: Path, expected_file: Path, required: bool) -> dict[str, Any]:
    ok = expected_file.exists()
    detail = str(path) if ok else f"expected {expected_file}"
    return {
        "name": name,
        "ok": ok,
        "required": required,
        "detail": detail,
    }


def render_template_string(raw: str, context: dict[str, str]) -> str:
    template = string.Template(raw)
    return template.safe_substitute(context)


def expand_path(value: str | Path) -> Path:
    return Path(value).expanduser().resolve()


def parse_plugin_formats(raw: str) -> list[str]:
    formats = [item.strip() for item in raw.split(",") if item.strip()]
    return formats or default_plugin_formats()


def default_plugin_formats() -> list[str]:
    formats = ["VST3", "Standalone"]
    if sys.platform == "darwin":
        formats.insert(1, "AU")
    return formats


def sanitize_project_dir_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9 _-]+", "", name).strip()
    cleaned = re.sub(r"\s+", "-", cleaned)
    return cleaned


def is_safe_project_name(name: str) -> bool:
    return bool(name.strip()) and re.fullmatch(r"[A-Za-z0-9 _-]+", name) is not None


def identifiers_for(name: str) -> dict[str, str]:
    words = re.findall(r"[A-Za-z0-9]+", name)
    if not words:
        raise BootstrapError("project name must contain at least one alphanumeric character")
    pascal = "".join(word[:1].upper() + word[1:] for word in words)
    snake = "_".join(word.lower() for word in words)
    slug = "-".join(word.lower() for word in words)
    return {
        "display_name": " ".join(words),
        "cmake_project_name": pascal,
        "pascal_name": pascal,
        "snake_name": snake,
        "slug": slug,
        "processor_class": f"{pascal}AudioProcessor",
        "editor_class": f"{pascal}AudioProcessorEditor",
    }


def make_four_char_code(seed: str) -> str:
    letters = "".join(character for character in seed if character.isalnum())
    letters = (letters + "Plug")[:4]
    return letters[:1].upper() + letters[1:4]


def cmake_bool(value: bool) -> str:
    return "TRUE" if value else "FALSE"


class BootstrapError(Exception):
    pass


if __name__ == "__main__":
    raise SystemExit(main())
