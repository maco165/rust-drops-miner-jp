"""
Packs the built executable together with the licenses, and the source code locations,
of everything that's inside of it. Meant to be started by pack.bat: with --check before a build,
and without it right after.
"""
from __future__ import annotations

import re
import ast
import sys
import zipfile
import platform
import subprocess
from pathlib import Path
from importlib import metadata
from os.path import normcase
from typing import Any, TYPE_CHECKING

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

from version import JP_VERSION  # noqa: E402

if TYPE_CHECKING:
    from collections import abc


APP_NAME = "Rust Drops Miner JP"
REPO_URL = "https://github.com/maco165/rust-drops-miner-jp"
DIST_PATH = Path(ROOT, "dist", APP_NAME)
# GitHub replaces spaces in the names of released files
ZIP_PATH = Path(ROOT, "dist", f"{APP_NAME.replace(' ', '-')}-v{JP_VERSION}.zip")
# Lists of everything PyInstaller has put into the executable, and into the folder next to it
COLLECT_PATH = Path(ROOT, "build", "build", "COLLECT-00.toc")
TOC_PATHS = [COLLECT_PATH, *(COLLECT_PATH.with_name(f"{name}-00.toc") for name in ("PKG", "PYZ"))]
# Texts for the packages that don't come with their license
EXTRA_LICENSES_PATH = Path(ROOT, "tools", "licenses")
# Packages that have no source code available on PyPI
SOURCE_URLS = {
    "pystray": "https://github.com/moses-palmer/pystray/tree/v{version}",
    "pywin32": "https://github.com/mhammond/pywin32/tree/b{version}",
}
# Packages with metadata that doesn't match the license text they come with
LICENSE_NAMES = {
    "pywin32": "BSD 形式 (Copyright Mark Hammond)",
}
NOTICE = """\
Rust Drops Miner JP に同梱しているもの

使い方と注意 (使うと、Twitch のアカウントが停止されるおそれがあります):
{repo_url}

このツール自身のコードは MIT License です (LICENSE.txt)。
exe と _internal フォルダには、下の一覧の部品が入っています。AGPL-3.0 の zendriver を含むため、その全体を AGPL-3.0 の条件で配布します。
それぞれのライセンスの本文は、licenses フォルダにあります。


■ ソースの場所

{repo_url}/tree/{commit}

setup_env.bat と tools の build.bat を順に実行すると、一覧の版の部品で exe を作り直せます。部品を、手を加えた版に替えて作ることもできます。


■ 同梱している部品
"""


def bundled_files(node: Any) -> abc.Iterator[Path]:
    if not isinstance(node, (list, tuple)):
        return
    if len(node) == 3 and all(isinstance(item, str) for item in node):
        # (name inside the executable, source path, type)
        if node[1] not in ('', '-'):
            yield Path(node[1])
        return
    for item in node:
        yield from bundled_files(item)


def check_dist() -> None:
    """Ensures that the licenses cover every file, and that nothing else gets published."""
    recorded = {
        normcase(name if type_ == "EXECUTABLE" else Path("_internal", name))
        for entries in ast.literal_eval(COLLECT_PATH.read_text(encoding="utf8"))
        for name, _, type_ in entries
    }
    present = {
        normcase(path.relative_to(DIST_PATH)) for path in DIST_PATH.rglob('*') if path.is_file()
    }
    if recorded != present:
        sys.exit('\n'.join([
            "The built folder doesn't match the list of what should be inside:",
            *sorted(recorded ^ present),
        ]))


def bundled_packages() -> list[metadata.Distribution]:
    owners = {
        normcase(dist.locate_file(file)): dist
        for dist in metadata.distributions()
        for file in dist.files or ()
    }
    packages: dict[str, metadata.Distribution] = {}
    unknown: set[str] = set()
    for toc_path in TOC_PATHS:
        for path in bundled_files(ast.literal_eval(toc_path.read_text(encoding="utf8"))):
            if (dist := owners.get(normcase(path))) is not None:
                packages[dist.name] = dist
            elif (
                "site-packages" in path.parts
                or path.is_relative_to(sys.prefix)  # env is inside of ROOT
                or not (path.is_relative_to(ROOT) or path.is_relative_to(sys.base_prefix))
            ):
                unknown.add(str(path))
    if unknown:
        sys.exit('\n'.join([
            "These files are inside the executable, but it's not known who made them:",
            *sorted(unknown),
        ]))
    return sorted(packages.values(), key=lambda dist: dist.name.lower())


def license_name(dist: metadata.Distribution) -> str:
    if dist.name in LICENSE_NAMES:
        return LICENSE_NAMES[dist.name]
    name: str = dist.metadata.get("License-Expression") or dist.metadata.get("License") or ''
    if not name or '\n' in name:
        # it's either missing, or it's the entire license text
        name = ", ".join(
            classifier.rpartition(" :: ")[2]
            for classifier in dist.metadata.get_all("Classifier", [])
            if classifier.startswith("License ::")
        )
    return name


def license_texts(dist: metadata.Distribution) -> dict[str, bytes]:
    texts: dict[str, bytes] = {}
    for file in dist.files or ():
        folder, *parts = file.parts
        if not folder.endswith(".dist-info"):
            continue
        in_licenses = parts[0] == "licenses"
        if in_licenses or re.search(r"licen[sc]e|copying|notice|authors", file.name, re.I):
            if in_licenses:
                del parts[0]
            texts['/'.join(parts)] = file.read_binary()
    extra_path = Path(EXTRA_LICENSES_PATH, f"{dist.name}.txt")
    if not texts and extra_path.exists():
        texts["LICENSE.txt"] = extra_path.read_bytes()
    return texts


def git(*args: str) -> str:
    return subprocess.run(
        ("git", *args), cwd=ROOT, check=True, capture_output=True, encoding="utf8"
    ).stdout.strip()


def main() -> None:
    # an archive from an earlier run can't be mistaken for the current one, if anything fails
    ZIP_PATH.unlink(missing_ok=True)
    if git("status", "--porcelain"):
        sys.exit("Commit the changes first - the archive has to point at the exact source code.")
    if "--check" in sys.argv[1:]:
        return
    check_dist()
    commit = git("rev-parse", "HEAD")
    python_version = platform.python_version()
    components = [(
        "Python",
        python_version,
        "PSF License (本文に、OpenSSL・Tcl/Tk・libffi・bzip2 などの分も入っています)",
        f"https://www.python.org/downloads/release/python-{python_version.replace('.', '')}/",
        {"LICENSE.txt": Path(sys.base_prefix, "LICENSE.txt").read_bytes()},
    )]
    for dist in bundled_packages():
        source_url = SOURCE_URLS.get(
            dist.name, "https://pypi.org/project/{name}/{version}/#files"
        ).format(name=dist.name, version=dist.version)
        components.append(
            (dist.name, dist.version, license_name(dist), source_url, license_texts(dist))
        )
    if missing := [name for name, _, license, _, texts in components if not (license and texts)]:
        sys.exit(f"No license found for: {', '.join(missing)}")

    notice = NOTICE.format(repo_url=REPO_URL, commit=commit)
    with zipfile.ZipFile(ZIP_PATH, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(DIST_PATH.rglob('*')):
            archive.write(path, Path(APP_NAME, path.relative_to(DIST_PATH)))
        archive.write(ROOT / "LICENSE", f"{APP_NAME}/LICENSE.txt")
        for name, version, license, source_url, texts in components:
            notice += f"\n{name} {version}\n  ライセンス: {license}\n  ソース: {source_url}\n"
            for path, text in texts.items():
                archive.writestr(f"{APP_NAME}/licenses/{name}-{version}/{path}", text)
        archive.writestr(f"{APP_NAME}/THIRD-PARTY-LICENSES.txt", notice.encode("utf-8-sig"))
    print(f"Packed {len(components)} components into: {ZIP_PATH}")
    if not git("branch", "--remotes", "--contains", commit):
        print("NOTE: This commit isn't pushed yet - the link to the source code won't work.")


if __name__ == "__main__":
    main()
