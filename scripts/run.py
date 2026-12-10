#!/usr/bin/env python3
"""Run the Aiken examples end to end.

The validators live in one Aiken project, onchain/. Each example is one
validator module (onchain/validators/<example>.ak) with an off-chain scenario
(offchain/src/examples/<example>.ts). This script:

  1. builds the project and runs its on-chain tests (aiken build, aiken check)
  2. optimises the blueprint with the Plutus optimiser (uplc optimise)
  3. certifies every optimiser pass (uplc optimise --certify)
  4. for each example: runs the off-chain scenario in the emulator with the raw
     and the optimised blueprint, compares size, CPU, memory and fees, and with
     --certify-agda type-checks its certificates with Agda

The comparison is written to out/report.md, logs and certificates to out/.

Environment:
  UPLC_OPT_FLAGS="..."   extra flags for `uplc optimise`
  CERTIFIED_ONLY=1       only run optimiser passes that have a certifier

Uses the toolchain in .tools/bin (see scripts/setup.py) if present, otherwise PATH.
"""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
ONCHAIN_DIRECTORY = REPOSITORY_ROOT / "onchain"
VALIDATORS_DIRECTORY = ONCHAIN_DIRECTORY / "validators"
RAW_BLUEPRINT = ONCHAIN_DIRECTORY / "plutus.json"
OPTIMISED_BLUEPRINT = ONCHAIN_DIRECTORY / "plutus.optimized.json"
OFFCHAIN_DIRECTORY = REPOSITORY_ROOT / "offchain"
# Written only after `npm ci` succeeds, so a failed or interrupted install
# (which can leave a partial node_modules) is never mistaken for a complete one.
NPM_INSTALL_COMPLETE_STAMP = OFFCHAIN_DIRECTORY / "node_modules" / ".npm-ci-complete"
OUTPUT_DIRECTORY = REPOSITORY_ROOT / "out"
FIXTURES_DIRECTORY = OUTPUT_DIRECTORY / "fixtures"
CERTIFICATES_DIRECTORY = OUTPUT_DIRECTORY / "certificates"
REPORT_FILE = OUTPUT_DIRECTORY / "report.md"
TOOLS_BIN_DIRECTORY = REPOSITORY_ROOT / ".tools" / "bin"
CERTIFICATE_MODULE_NAME = "AikenExamples"  # the Agda module uplc writes certificates into

# `npm ci` installs exactly what package-lock.json pins (checked against its
# integrity hashes). --ignore-scripts stops dependencies from running their own
# install scripts: none are needed, since every native part ships prebuilt.
# What a validator title (`<module>.<validator>.<handler>`) and a CBOR argument
# in a fixture trace may look like. Titles become directory names under
# out/fixtures/, so anything else (e.g. "../") is rejected.
VALIDATOR_TITLE_PATTERN = re.compile(r"[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)+")
HEX_PATTERN = re.compile(r"([0-9a-f]{2})+")

NPM_CLEAN_INSTALL = ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund", "--loglevel=error"]


# --- data -------------------------------------------------------------------------


@dataclass(frozen=True)
class Options:
    examples: list[str]
    check_certificates_with_agda: bool
    optimiser_flags: list[str]


@dataclass(frozen=True)
class Budget:
    cpu: int
    memory: int


@dataclass(frozen=True)
class ValidatorComparison:
    title: str
    raw_size: int
    optimised_size: int
    raw_budget: Budget | None  # None when the validator has no fixture
    optimised_budget: Budget | None


@dataclass(frozen=True)
class ScenarioCost:
    fee: int
    cpu: int
    memory: int


@dataclass(frozen=True)
class ExampleResult:
    name: str
    validators: list[ValidatorComparison]
    raw_scenario_cost: ScenarioCost
    optimised_scenario_cost: ScenarioCost
    certified: bool


class CommandFailed(Exception):
    pass


# --- main -------------------------------------------------------------------------


def main() -> int:
    options = parse_arguments()
    use_toolchain_from_setup()
    check_tools_are_installed(options)
    install_offchain_dependencies_if_missing()

    test_report = build_and_test()
    write_fixture_arguments(test_report)
    optimise(options)
    certificates_generated = generate_certificates(options)

    results = [run_example(example, options, certificates_generated) for example in options.examples]

    report = render_report(results, options)
    REPORT_FILE.write_text(report)
    log_step(f"report written to {REPORT_FILE.relative_to(REPOSITORY_ROOT)}")

    all_certified = all(result.certified for result in results)
    return 0 if all_certified else 1


def run_example(example: str, options: Options, certificates_generated: bool) -> ExampleResult:
    raw_scenario_cost = run_offchain_scenario(example, RAW_BLUEPRINT, "raw")
    optimised_scenario_cost = run_offchain_scenario(example, OPTIMISED_BLUEPRINT, "optimized")
    validators = compare_validators(example)
    certified = certificates_generated and check_certificates(example, options)

    return ExampleResult(
        name=example,
        validators=validators,
        raw_scenario_cost=raw_scenario_cost,
        optimised_scenario_cost=optimised_scenario_cost,
        certified=certified,
    )


# --- setup ------------------------------------------------------------------------


def parse_arguments() -> Options:
    available_examples = sorted(module.stem for module in VALIDATORS_DIRECTORY.glob("*.ak"))
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("examples", nargs="*", help=f"examples to run (default: all of {', '.join(available_examples)})")
    parser.add_argument("--certify-agda", action="store_true", help="type-check the certificates with Agda")
    arguments = parser.parse_args()

    for example in arguments.examples:
        if example not in available_examples:
            parser.error(f"unknown example '{example}' (available: {', '.join(available_examples)})")

    return Options(
        examples=arguments.examples or available_examples,
        check_certificates_with_agda=arguments.certify_agda,
        optimiser_flags=optimiser_flags_from_environment(),
    )


def optimiser_flags_from_environment() -> list[str]:
    flags = []
    if os.environ.get("CERTIFIED_ONLY"):
        flags.append("--certified-opts-only")
    flags += shlex.split(os.environ.get("UPLC_OPT_FLAGS", ""))
    return flags


def use_toolchain_from_setup() -> None:
    if TOOLS_BIN_DIRECTORY.is_dir():
        os.environ["PATH"] = f"{TOOLS_BIN_DIRECTORY}{os.pathsep}{os.environ['PATH']}"


def check_tools_are_installed(options: Options) -> None:
    required_tools = ["aiken", "uplc", "node", "npm"]
    if options.check_certificates_with_agda:
        required_tools.append("agda")
    missing_tools = [tool for tool in required_tools if shutil.which(tool) is None]
    if missing_tools:
        raise CommandFailed(
            f"not found: {', '.join(missing_tools)}. "
            "Install them (see README), or run 'python3 scripts/setup.py' or 'nix develop'."
        )


def install_offchain_dependencies_if_missing() -> None:
    if NPM_INSTALL_COMPLETE_STAMP.exists():
        return
    log_step("offchain: npm ci")
    shutil.rmtree(OFFCHAIN_DIRECTORY / "node_modules", ignore_errors=True)
    run_command(NPM_CLEAN_INSTALL, working_directory=OFFCHAIN_DIRECTORY)
    NPM_INSTALL_COMPLETE_STAMP.touch()


# --- 1. build and test ----------------------------------------------------------------


def build_and_test() -> dict:
    """Build the validators and run their tests. Returns aiken check's JSON report."""
    log_step("onchain: aiken build + check")
    OUTPUT_DIRECTORY.mkdir(exist_ok=True)
    run_command(["aiken", "build"], working_directory=ONCHAIN_DIRECTORY,
                log_file=OUTPUT_DIRECTORY / "aiken-build.log")
    test_report_json = run_command(["aiken", "check"], working_directory=ONCHAIN_DIRECTORY,
                                   log_file=OUTPUT_DIRECTORY / "aiken-check.log")
    test_report = json.loads(test_report_json)
    summary = test_report["summary"]
    log_success(f"{summary['passed']}/{summary['total']} on-chain tests passed")
    return test_report


def write_fixture_arguments(test_report: dict) -> None:
    """Save the fixture arguments in the layout of `uplc --eval-args-dir`:
    <fixtures>/<validator title>/0, 1, ... (hex CBOR, in application order)."""
    shutil.rmtree(FIXTURES_DIRECTORY, ignore_errors=True)
    for validator_title, arguments in fixture_arguments(test_report).items():
        validator_directory = FIXTURES_DIRECTORY / validator_title
        validator_directory.mkdir(parents=True)
        for position, argument_hex in enumerate(arguments):
            (validator_directory / str(position)).write_text(argument_hex)
        log_detail(f"fixture: {validator_title}")


def fixture_arguments(test_report: dict) -> dict[str, list[str]]:
    """Each `fixture_*` test traces `fixture:<validator title>: <cbor hex>` once per
    argument of that validator, in application order (see onchain/lib/fixture.ak)."""
    arguments_by_validator: dict[str, list[str]] = {}
    for module in test_report["modules"]:
        for test in module["tests"]:
            if not test["title"].startswith("fixture_"):
                continue
            for trace in test.get("traces", []):
                if not trace.startswith("fixture:"):
                    continue
                validator_title, argument_hex = parse_fixture_trace(trace)
                arguments_by_validator.setdefault(validator_title, []).append(argument_hex)
    return arguments_by_validator


def parse_fixture_trace(trace: str) -> tuple[str, str]:
    """'fixture:<validator title>: <cbor hex>' -> (validator title, cbor hex)"""
    validator_title, separator, argument_hex = trace.removeprefix("fixture:").partition(": ")
    argument_hex = argument_hex.strip().lower()
    if not separator or not VALIDATOR_TITLE_PATTERN.fullmatch(validator_title) or not HEX_PATTERN.fullmatch(argument_hex):
        raise CommandFailed(f"malformed fixture trace (expected 'fixture:<validator title>: <cbor hex>'): {trace[:200]}")
    return validator_title, argument_hex


def fixture_arguments_flag() -> list:
    if FIXTURES_DIRECTORY.is_dir():
        return ["--eval-args-dir", FIXTURES_DIRECTORY]
    return []


# --- 2. optimise ----------------------------------------------------------------------


def optimise(options: Options) -> None:
    log_step("onchain: uplc optimise")
    run_command(
        [
            "uplc", "optimise", "--if", "blueprint", "--of", "blueprint",
            "-i", RAW_BLUEPRINT, "-o", OPTIMISED_BLUEPRINT,
            *fixture_arguments_flag(), *options.optimiser_flags,
        ],
        log_file=OUTPUT_DIRECTORY / "optimise.log",
    )


# --- 3. certify -----------------------------------------------------------------------


def generate_certificates(options: Options) -> bool:
    """Write a certifier report and an Agda certificate project per validator.
    uplc writes either the readable reports or the Agda projects, so run it twice.
    Returns False if the certifier rejected an optimisation."""
    log_step("onchain: certifying optimiser passes")
    shutil.rmtree(CERTIFICATES_DIRECTORY, ignore_errors=True)
    CERTIFICATES_DIRECTORY.mkdir(parents=True)
    certify_command = [
        "uplc", "optimise", "--if", "blueprint", "--of", "blueprint",
        "-i", RAW_BLUEPRINT, "-o", os.devnull,
        "--certify", CERTIFICATE_MODULE_NAME, *options.optimiser_flags,
    ]
    try:
        run_command(
            certify_command + ["--certifier-report", "report.txt", *fixture_arguments_flag()],
            working_directory=CERTIFICATES_DIRECTORY,
            log_file=CERTIFICATES_DIRECTORY / "certify-report.log",
        )
        run_command(
            certify_command + ["--certifier-project"],
            working_directory=CERTIFICATES_DIRECTORY,
            log_file=CERTIFICATES_DIRECTORY / "certify-project.log",
        )
    except CommandFailed:
        log_warning("the certifier rejected an optimisation")
        return False
    log_detail(f"reports and Agda projects: {CERTIFICATES_DIRECTORY.relative_to(REPOSITORY_ROOT)}")
    return True


# --- 4. per example: off-chain scenario -----------------------------------------------


def run_offchain_scenario(example: str, blueprint: Path, label: str) -> ScenarioCost:
    """Run the example's transactions in the emulator; its output is shown as it runs."""
    log_step(f"{example}: off-chain scenario ({label} blueprint)")
    result_directory = OUTPUT_DIRECTORY / example
    result_directory.mkdir(parents=True, exist_ok=True)
    result_file = result_directory / f"e2e.{label}.json"
    run_command_showing_output(
        ["node", "--import", "tsx", "src/run.ts", example, blueprint, "--json", result_file],
        working_directory=OFFCHAIN_DIRECTORY,
    )
    total = json.loads(result_file.read_text())["total"]
    return ScenarioCost(fee=int(total["fee"]), cpu=int(total["cpu"]), memory=int(total["memory"]))


# --- 4. per example: compare ----------------------------------------------------------


def compare_validators(example: str) -> list[ValidatorComparison]:
    raw_validators = read_validators(RAW_BLUEPRINT, example)
    optimised_validators = read_validators(OPTIMISED_BLUEPRINT, example)
    comparisons = []
    for title, raw_code in raw_validators.items():
        optimised_code = optimised_validators[title]
        fixture_directory = FIXTURES_DIRECTORY / title
        has_fixture = fixture_directory.is_dir()
        comparison = ValidatorComparison(
            title=title,
            raw_size=script_size_in_bytes(raw_code),
            optimised_size=script_size_in_bytes(optimised_code),
            raw_budget=measure_budget(raw_code, fixture_directory) if has_fixture else None,
            optimised_budget=measure_budget(optimised_code, fixture_directory) if has_fixture else None,
        )
        log_success(f"{title}: {comparison.raw_size} → {comparison.optimised_size} bytes "
                    f"({percentage_change(comparison.raw_size, comparison.optimised_size)})")
        comparisons.append(comparison)
    return comparisons


def read_validators(blueprint: Path, example: str) -> dict[str, str]:
    """Title -> compiled code (hex) of the example's validators. Skips Aiken's
    `.else` fallback handlers, which share the code of the validator they belong to."""
    validators = json.loads(blueprint.read_text())["validators"]
    return {
        validator["title"]: validator["compiledCode"]
        for validator in validators
        if validator["title"].startswith(f"{example}.") and not validator["title"].endswith(".else")
    }


def script_size_in_bytes(compiled_code_hex: str) -> int:
    return len(compiled_code_hex) // 2


def measure_budget(compiled_code_hex: str, fixture_directory: Path) -> Budget:
    """Apply the validator to its fixture arguments and evaluate it on the CEK machine."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        work = Path(temporary_directory)
        script_file = work / "script.hex"
        script_file.write_text(compiled_code_hex)
        argument_files = write_arguments_as_binary_cbor(fixture_directory, work)
        applied_script = work / "applied.flat"
        run_command(["uplc", "apply-to-cbor-data", script_file, *argument_files, "-o", applied_script])
        evaluation = run_command(["uplc", "evaluate", "-i", applied_script, "--counting"])
    return Budget(
        cpu=read_budget_line(evaluation, "CPU budget"),
        memory=read_budget_line(evaluation, "Memory budget"),
    )


def write_arguments_as_binary_cbor(fixture_directory: Path, destination: Path) -> list[Path]:
    argument_count = len(list(fixture_directory.iterdir()))
    argument_files = []
    for position in range(argument_count):  # files are named 0, 1, ... in application order
        argument_hex = (fixture_directory / str(position)).read_text()
        argument_file = destination / f"argument-{position}.cbor"
        argument_file.write_bytes(bytes.fromhex(argument_hex))
        argument_files.append(argument_file)
    return argument_files


def read_budget_line(evaluation_output: str, label: str) -> int:
    match = re.search(rf"{label}:\s*(\d+)", evaluation_output)
    if match is None:
        raise CommandFailed(f"no '{label}' in the output of uplc evaluate:\n{evaluation_output}")
    return int(match.group(1))


# --- 4. per example: check certificates -----------------------------------------------


def check_certificates(example: str, options: Options) -> bool:
    """Summarise the certifier report of each of the example's validators, and with
    --certify-agda type-check their certificates. Returns False if one fails."""
    all_certified = True
    for title in read_validators(RAW_BLUEPRINT, example):
        all_certified &= log_certifier_summary(title)
        if options.check_certificates_with_agda:
            all_certified &= check_certificate_with_agda(example, title)
    return all_certified


def log_certifier_summary(title: str) -> bool:
    """Log how many optimiser passes were certified. Returns False if there is no report."""
    report = CERTIFICATES_DIRECTORY / f"report-{title}.txt"
    if not report.is_file():
        log_warning(f"{title}: the certifier wrote no report")
        return False
    passes = [line for line in report.read_text().splitlines() if line.startswith("Pass ")]
    certified_passes = [line for line in passes if "✅" in line]
    uncertified_pass_names = sorted({pass_name(line) for line in passes if "⚠" in line})
    message = f"{title}: {len(certified_passes)}/{len(passes)} passes certified"
    if uncertified_pass_names:
        message += f" (no certifier yet: {', '.join(uncertified_pass_names)})"
    log_success(message)
    return True


def pass_name(report_line: str) -> str:
    """'Pass 5: Case-of-Case  ⚠ (certifier unavailable)' -> 'Case-of-Case'"""
    return re.sub(r"^Pass \d+: (.*?)\s+(✅|⚠).*$", r"\1", report_line)


def check_certificate_with_agda(example: str, title: str) -> bool:
    project = find_agda_project(title)
    if project is None:
        log_warning(f"{title}: no Agda project was generated")
        return False
    log_step(f"{example}: agda type-checking the certificate for {title}")
    try:
        run_command(["agda", f"src/{CERTIFICATE_MODULE_NAME}.agda"],
                    working_directory=project, log_file=project / "agda.log")
    except CommandFailed:
        log_warning(f"{title}: the certificate did NOT type-check (see {project / 'agda.log'})")
        return False
    log_success(f"{title}: Agda accepted the certificate for every certified pass")
    return True


def find_agda_project(title: str) -> Path | None:
    """uplc names the project <Module>-<validator title>-<number>."""
    pattern = f"{CERTIFICATE_MODULE_NAME}-{title}-*"
    projects = sorted(path for path in CERTIFICATES_DIRECTORY.glob(pattern) if path.is_dir())
    return projects[0] if projects else None


# --- report ---------------------------------------------------------------------------


def render_report(results: list[ExampleResult], options: Options) -> str:
    uplc_version = run_command(["uplc", "--version"]).split()[0]
    lines = ["# Optimiser report", "", f"Raw `aiken build` output vs. `uplc optimise` ({uplc_version})."]
    if options.optimiser_flags:
        lines.append(f"Optimiser flags: `{' '.join(options.optimiser_flags)}`.")
    lines += ["", "## Per validator (fixture ScriptContext)", ""]
    lines += [
        "| validator | size (bytes) | Δ size | CPU | Δ CPU | memory | Δ mem |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for result in results:
        lines += [validator_row(validator) for validator in result.validators]
    lines += ["", "## End-to-end (emulator, all transactions of the scenario)", ""]
    lines += [
        "| example | fees (lovelace) | Δ fees | CPU | Δ CPU | memory | Δ mem |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    lines += [scenario_row(result) for result in results]
    lines += ["", "Per-pass breakdowns: `out/optimise.log` and `out/certificates/`.", ""]
    return "\n".join(lines)


def validator_row(validator: ValidatorComparison) -> str:
    cells = [f"`{validator.title}`", *change_cells(validator.raw_size, validator.optimised_size)]
    if validator.raw_budget and validator.optimised_budget:
        cells += change_cells(validator.raw_budget.cpu, validator.optimised_budget.cpu)
        cells += change_cells(validator.raw_budget.memory, validator.optimised_budget.memory)
    else:
        cells += ["–"] * 4
    return table_row(cells)


def scenario_row(result: ExampleResult) -> str:
    raw, optimised = result.raw_scenario_cost, result.optimised_scenario_cost
    cells = [result.name]
    cells += change_cells(raw.fee, optimised.fee)
    cells += change_cells(raw.cpu, optimised.cpu)
    cells += change_cells(raw.memory, optimised.memory)
    return table_row(cells)


def change_cells(before: int, after: int) -> list[str]:
    return [f"{before} → {after}", percentage_change(before, after)]


def percentage_change(before: int, after: int) -> str:
    if before == 0:
        return "n/a"
    return f"{(after - before) * 100 / before:+.2f}%"


def table_row(cells: list[str]) -> str:
    return "| " + " | ".join(cells) + " |"


# --- commands -------------------------------------------------------------------------


def run_command(command: list, working_directory: Path | None = None, log_file: Path | None = None) -> str:
    """Run a command and return its stdout. Its output is saved to log_file, if
    given. On failure, show the end of the output and raise CommandFailed."""
    result = subprocess.run([str(part) for part in command], cwd=working_directory,
                            capture_output=True, text=True)
    combined_output = result.stdout + result.stderr
    if log_file is not None:
        log_file.write_text(combined_output)
    if result.returncode != 0:
        print(combined_output[-3000:], file=sys.stderr)
        raise CommandFailed(describe_failure(command, log_file))
    return result.stdout


def run_command_showing_output(command: list, working_directory: Path) -> None:
    result = subprocess.run([str(part) for part in command], cwd=working_directory)
    if result.returncode != 0:
        raise CommandFailed(describe_failure(command, None))


def describe_failure(command: list, log_file: Path | None) -> str:
    description = f"`{' '.join(str(part) for part in command[:3])} ...` failed"
    if log_file is not None:
        description += f" (log: {log_file.relative_to(REPOSITORY_ROOT)})"
    return description


# --- output ---------------------------------------------------------------------------

# Terminal colour codes (ANSI SGR)
BOLD_BLUE = "1;34"
GREEN = "32"
YELLOW = "33"
DIM = "2"


def use_colours() -> bool:
    """Colour the output only on a terminal, and never when NO_COLOR is set."""
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return False
    return sys.stderr.isatty()


def coloured(text: str, colour_code: str) -> str:
    if not use_colours():
        return text
    return f"\033[{colour_code}m{text}\033[0m"


def log_step(message: str) -> None:
    print(coloured(f"> {message}", BOLD_BLUE), file=sys.stderr, flush=True)


def log_success(message: str) -> None:
    print(f"{coloured('✔', GREEN)} {message}", file=sys.stderr, flush=True)


def log_warning(message: str) -> None:
    print(f"{coloured('!', YELLOW)} {message}", file=sys.stderr, flush=True)


def log_detail(message: str) -> None:
    print(coloured(message, DIM), file=sys.stderr, flush=True)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except CommandFailed as error:
        sys.exit(f"error: {error}")
