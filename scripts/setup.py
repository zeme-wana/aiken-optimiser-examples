#!/usr/bin/env python3
"""Install the toolchain for the Aiken examples into ./.tools.

Installs pinned, checksum-verified prebuilt binaries of aiken, uplc and Agda,
the Agda libraries that optimiser certificates need (agda-stdlib and
plutus-metatheory), and the off-chain npm dependencies. Nothing is installed
globally. Running it again only installs what is missing or out of date.

Needs Python >= 3.12 and Node.js >= 20 with npm. `nix develop` provides both
and runs this script for you. Afterwards, put .tools/bin on your PATH to use
the tools directly.

To bump a tool, change its version and checksum in the pinned versions below.
"""

import argparse
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

# --- pinned versions ------------------------------------------------------------

AIKEN_VERSION = "1.1.24"
PLUTUS_VERSION = "1.72.0.0"  # uplc and plutus-metatheory come from the same release
AGDA_VERSION = "2.8.0"
AGDA_STDLIB_VERSION = "2.3"

AIKEN_RELEASE_URL = f"https://github.com/aiken-lang/aiken/releases/download/v{AIKEN_VERSION}"
PLUTUS_RELEASE_URL = f"https://github.com/IntersectMBO/plutus/releases/download/{PLUTUS_VERSION}"
AGDA_RELEASE_URL = f"https://github.com/agda/agda/releases/download/v{AGDA_VERSION}"
AGDA_STDLIB_URL = f"https://github.com/agda/agda-stdlib/archive/refs/tags/v{AGDA_STDLIB_VERSION}.tar.gz"


@dataclass(frozen=True)
class Download:
    url: str
    sha256: str

    @property
    def file_name(self) -> str:
        return self.url.rsplit("/", 1)[1]


@dataclass(frozen=True)
class PlatformDownloads:
    aiken: Download
    uplc: Download
    agda: Download


@dataclass(frozen=True)
class AgdaLibrary:
    name: str
    download: Download
    library_file: str  # the .agda-lib file inside the unpacked library


DOWNLOADS_BY_PLATFORM = {
    ("Darwin", "arm64"): PlatformDownloads(
        aiken=Download(
            f"{AIKEN_RELEASE_URL}/aiken-aarch64-apple-darwin.tar.gz",
            "5faa52fb466686ad511c00e1b85c0d3eb0620b13192b064e116f80892e419676",
        ),
        uplc=Download(
            f"{PLUTUS_RELEASE_URL}/uplc-aarch64-darwin-ghc96",
            "594dff349e9056bb5cc6fcef37ebff2f303a30aa20728be23fef4a8de036d5b6",
        ),
        agda=Download(
            f"{AGDA_RELEASE_URL}/Agda-v{AGDA_VERSION}-macOS-arm64.tar.xz",
            "9a35071eb9747f984177f48e1ba7008a9cebccfc259a40a0a84b29ffc2ec2db6",
        ),
    ),
    ("Linux", "x86_64"): PlatformDownloads(
        aiken=Download(
            f"{AIKEN_RELEASE_URL}/aiken-x86_64-unknown-linux-musl.tar.gz",
            "c378acccdaf9533f3375ea623c948d3dcb21f7e8c5ecbb741162c53653470b13",
        ),
        uplc=Download(
            f"{PLUTUS_RELEASE_URL}/uplc-x86_64-linux-ghc96",
            "e89aefbc8e83941e8939cbb1cd5c3fb9c4468c8b3e153b856e53244e889d0cef",
        ),
        agda=Download(
            f"{AGDA_RELEASE_URL}/Agda-v{AGDA_VERSION}-linux.tar.xz",
            "824081b8dcbe431289a50ac6bd83e451f390c51c3884ac7a8c4a5c0df2632faf",
        ),
    ),
}

AGDA_LIBRARIES = [
    AgdaLibrary(
        name="agda-stdlib",
        download=Download(
            AGDA_STDLIB_URL,
            "407286af16f2b5b8aebe577b3610ae9b40ce296ed3c03c66444b5801c2fa3012",
        ),
        library_file="standard-library.agda-lib",
    ),
    AgdaLibrary(
        name="plutus-metatheory",
        download=Download(
            f"{PLUTUS_RELEASE_URL}/plutus-metatheory.tar.gz",
            "aee69cd730972dac1d5f7271b4bc8650642c641903421611f92d682867920a5c",
        ),
        library_file="plutus-metatheory.agda-lib",
    ),
]

# --- where things go --------------------------------------------------------------

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIRECTORY = REPOSITORY_ROOT / ".tools"
BIN_DIRECTORY = TOOLS_DIRECTORY / "bin"
DOWNLOAD_CACHE_DIRECTORY = TOOLS_DIRECTORY / "cache"
AGDA_HOME = TOOLS_DIRECTORY / "agda"
AGDA_REAL_BINARY = AGDA_HOME / "bin" / "agda"
AGDA_WRAPPER = BIN_DIRECTORY / "agda"
AGDA_DATA_DIRECTORY = AGDA_HOME / "data"
AGDA_LIBRARIES_FILE = AGDA_HOME / "libraries"
PRECOMPILED_STAMP = AGDA_HOME / ".precompiled"
OFFCHAIN_DIRECTORY = REPOSITORY_ROOT / "offchain"
# Written only after `npm ci` succeeds, so a failed or interrupted install
# (which can leave a partial node_modules) is never mistaken for a complete one.
NPM_INSTALL_COMPLETE_STAMP = OFFCHAIN_DIRECTORY / "node_modules" / ".npm-ci-complete"

# `npm ci` installs exactly what package-lock.json pins (checked against its
# integrity hashes). --ignore-scripts stops dependencies from running their own
# install scripts: none are needed, since every native part ships prebuilt.
NPM_CLEAN_INSTALL = ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund", "--loglevel=error"]

# Give up on a download that stalls for this many seconds.
DOWNLOAD_TIMEOUT_SECONDS = 60

# .tools/bin/agda is this wrapper. It runs the real binary with our libraries
# file (AGDA_DIR) and data files (Agda_datadir), so that Agda needs no other
# configuration and writes nothing to ~/.local/share/agda.
AGDA_WRAPPER_SCRIPT = """\
#!/bin/sh
# Generated by scripts/setup.py: run the pinned Agda with this repository's libraries.
agda_home="$(cd "$(dirname "$0")/../agda" && pwd)"
AGDA_DIR="$agda_home" Agda_datadir="$agda_home/data" exec "$agda_home/bin/agda" "$@"
"""

# The plutus-metatheory modules that optimiser certificates import. Compiling
# them once here makes the first certificate check fast.
MODULES_USED_BY_CERTIFICATES = [
    "VerifiedCompilation",
    "VerifiedCompilation.Certificate",
    "VerifiedCompilation.Trace",
    "Untyped",
    "Utils",
]


class SetupError(Exception):
    pass


# --- main -----------------------------------------------------------------------


def main() -> None:
    parse_arguments()
    check_python_version()
    downloads = downloads_for_this_platform()
    check_node_is_installed()

    install_aiken(downloads.aiken)
    install_uplc(downloads.uplc)
    install_offchain_dependencies()
    install_agda(downloads.agda)
    install_agda_libraries()
    precompile_plutus_metatheory()

    log_step(f"toolchain ready in {BIN_DIRECTORY.relative_to(REPOSITORY_ROOT)}")
    log_detail("try: python3 scripts/run.py hello_world")


def parse_arguments() -> None:
    argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    ).parse_args()


# --- prerequisites ----------------------------------------------------------------


def check_python_version() -> None:
    if sys.version_info < (3, 12):
        raise SetupError(f"Python >= 3.12 is required (found {platform.python_version()})")


def downloads_for_this_platform() -> PlatformDownloads:
    this_platform = (platform.system(), platform.machine())
    if this_platform not in DOWNLOADS_BY_PLATFORM:
        raise SetupError(
            f"there are no prebuilt binaries for {platform.system()} {platform.machine()}; "
            "install the toolchain yourself (see README)"
        )
    return DOWNLOADS_BY_PLATFORM[this_platform]


def check_node_is_installed() -> None:
    node_version = command_output(["node", "--version"])  # e.g. "v22.11.0"
    if not node_version or not shutil.which("npm"):
        raise SetupError("Node.js >= 20 with npm is required (https://nodejs.org), or use 'nix develop'")
    major_version = int(node_version.lstrip("v").split(".")[0])
    if major_version < 20:
        raise SetupError(f"Node.js >= 20 is required (found {node_version.strip()})")


# --- tools ----------------------------------------------------------------------


def install_aiken(download: Download) -> None:
    aiken = BIN_DIRECTORY / "aiken"
    installed_version = command_output([aiken, "--version"])  # e.g. "aiken v1.1.24+bacbeb3"
    if installed_version.startswith(f"aiken v{AIKEN_VERSION}+"):
        log_success(f"aiken {AIKEN_VERSION}")
        return
    log_step(f"installing aiken {AIKEN_VERSION}")
    archive = download_verified(download)
    install_executable(read_file_from_archive(archive, "aiken"), aiken)


def install_uplc(download: Download) -> None:
    uplc = BIN_DIRECTORY / "uplc"
    installed_version = command_output([uplc, "--version"])  # e.g. "1.72.0.0 - git rev ..."
    if installed_version.startswith(f"{PLUTUS_VERSION} "):
        log_success(f"uplc {PLUTUS_VERSION}")
        return
    log_step(f"installing uplc {PLUTUS_VERSION}")
    binary = download_verified(download)
    install_executable(binary.read_bytes(), uplc)


def install_offchain_dependencies() -> None:
    node_modules = OFFCHAIN_DIRECTORY / "node_modules"
    lock_file = OFFCHAIN_DIRECTORY / "package-lock.json"
    is_up_to_date = (
        NPM_INSTALL_COMPLETE_STAMP.exists()
        and NPM_INSTALL_COMPLETE_STAMP.stat().st_mtime >= lock_file.stat().st_mtime
    )
    if is_up_to_date:
        log_success("off-chain npm dependencies")
        return
    log_step("installing off-chain npm dependencies (npm ci)")
    shutil.rmtree(node_modules, ignore_errors=True)
    subprocess.run(
        NPM_CLEAN_INSTALL,
        cwd=OFFCHAIN_DIRECTORY,
        stdout=subprocess.DEVNULL,
        check=True,
    )
    NPM_INSTALL_COMPLETE_STAMP.touch()  # newer than package-lock.json


def install_agda(download: Download) -> None:
    installed_version = command_output([AGDA_REAL_BINARY, "--version"])  # e.g. "Agda version 2.8.0-3d04bac"
    if installed_version.startswith(f"Agda version {AGDA_VERSION}-"):
        log_success(f"agda {AGDA_VERSION}")
    else:
        log_step(f"installing agda {AGDA_VERSION}")
        archive = download_verified(download)
        install_executable(read_file_from_archive(archive, "agda"), AGDA_REAL_BINARY)
    install_executable(AGDA_WRAPPER_SCRIPT.encode(), AGDA_WRAPPER)
    unpack_agda_data_files()


def unpack_agda_data_files() -> None:
    """Agda embeds its data files (Agda.Primitive, ...) and unpacks them with --setup."""
    AGDA_DATA_DIRECTORY.mkdir(parents=True, exist_ok=True)
    full_version = command_output([AGDA_WRAPPER, "--numeric-version"]).strip()
    if not (AGDA_DATA_DIRECTORY / full_version).is_dir():
        subprocess.run([AGDA_WRAPPER, "--setup"], stdout=subprocess.DEVNULL, check=True)


# --- Agda libraries ---------------------------------------------------------------


def install_agda_libraries() -> None:
    for library in AGDA_LIBRARIES:
        install_agda_library(library)
    write_agda_libraries_file()


def install_agda_library(library: AgdaLibrary) -> None:
    library_directory = AGDA_HOME / library.name
    stamp = library_directory / ".sha256"
    if read_stamp(stamp) == library.download.sha256:
        log_success(library.name)
        return
    log_step(f"installing {library.name}")
    archive = download_verified(library.download)
    unpack_archive_without_top_directory(archive, library_directory)
    write_stamp(stamp, library.download.sha256)


def write_agda_libraries_file() -> None:
    """The file Agda reads (via AGDA_DIR) to find the installed libraries."""
    lines = [f"{AGDA_HOME / library.name / library.library_file}\n" for library in AGDA_LIBRARIES]
    AGDA_LIBRARIES_FILE.write_text("".join(lines))


def precompile_plutus_metatheory() -> None:
    wanted_stamp = " ".join([AGDA_VERSION] + [library.download.sha256 for library in AGDA_LIBRARIES])
    if read_stamp(PRECOMPILED_STAMP) == wanted_stamp:
        log_success("plutus-metatheory compiled")
        return
    log_step("pre-compiling plutus-metatheory (one-off, takes a few minutes)")
    metatheory_directory = AGDA_HOME / "plutus-metatheory"
    module_text = "module Certificates where\n"
    module_text += "".join(f"import {module}\n" for module in MODULES_USED_BY_CERTIFICATES)
    (metatheory_directory / "src" / "Certificates.agda").write_text(module_text)

    log_file = AGDA_HOME / "precompile.log"
    result = subprocess.run(
        [AGDA_WRAPPER, "src/Certificates.agda"],
        cwd=metatheory_directory,
        capture_output=True,
        text=True,
    )
    log_file.write_text(result.stdout + result.stderr)
    if result.returncode != 0:
        raise SetupError(f"pre-compiling plutus-metatheory failed, see {log_file}")
    write_stamp(PRECOMPILED_STAMP, wanted_stamp)


# --- downloads and files ----------------------------------------------------------


def download_verified(download: Download) -> Path:
    """Download into the cache (once) and check the file against its pinned sha256."""
    cached_file = DOWNLOAD_CACHE_DIRECTORY / download.file_name
    if cached_file.is_file() and sha256_of(cached_file.read_bytes()) == download.sha256:
        return cached_file

    log_detail(f"downloading {download.url}")
    with urllib.request.urlopen(download.url, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:
        contents = response.read()
    actual_sha256 = sha256_of(contents)
    if actual_sha256 != download.sha256:
        raise SetupError(
            f"checksum mismatch for {download.url}\n"
            f"  expected {download.sha256}\n"
            f"  got      {actual_sha256}"
        )
    DOWNLOAD_CACHE_DIRECTORY.mkdir(parents=True, exist_ok=True)
    cached_file.write_bytes(contents)
    return cached_file


def sha256_of(contents: bytes) -> str:
    return hashlib.sha256(contents).hexdigest()


def read_file_from_archive(archive: Path, file_name: str) -> bytes:
    """The contents of the file called `file_name`, wherever it is in the archive."""
    with tarfile.open(archive) as tar:
        for member in tar.getmembers():
            if member.isfile() and Path(member.name).name == file_name:
                return tar.extractfile(member).read()
    raise SetupError(f"{archive.name} contains no file called {file_name}")


def unpack_archive_without_top_directory(archive: Path, destination: Path) -> None:
    """Like `tar -x --strip-components=1`: release archives wrap everything in one directory."""
    shutil.rmtree(destination, ignore_errors=True)
    with tarfile.open(archive) as tar:
        members = []
        for member in tar.getmembers():
            path_parts = Path(member.name).parts
            if len(path_parts) > 1:
                members.append(member.replace(name=str(Path(*path_parts[1:]))))
        tar.extractall(destination, members=members, filter="data")


def install_executable(contents: bytes, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Remove first rather than overwrite: macOS kills a signed binary that is
    # modified in place.
    destination.unlink(missing_ok=True)
    destination.write_bytes(contents)
    destination.chmod(0o755)


def read_stamp(stamp: Path) -> str:
    if not stamp.is_file():
        return ""
    return stamp.read_text().strip()


def write_stamp(stamp: Path, value: str) -> None:
    stamp.write_text(value + "\n")


def command_output(command: list) -> str:
    """The command's stdout, or "" if it is not installed or fails."""
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return ""
    return result.stdout


# --- output -----------------------------------------------------------------------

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


def log_detail(message: str) -> None:
    print(coloured(message, DIM), file=sys.stderr, flush=True)


if __name__ == "__main__":
    try:
        main()
    except (SetupError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"error: {error}")
