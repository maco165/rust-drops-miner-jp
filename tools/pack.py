"""
Packs the built executable together with the licenses, and the source code locations,
of everything that's inside of it. Meant to be started by pack.bat or pack.sh: with --check
before a build, and without it right after.
"""
from __future__ import annotations

import io
import re
import ast
import sys
import time
import tarfile
import zipfile
import platform
import sysconfig
import subprocess
from pathlib import Path
from importlib import metadata
from os.path import normcase
from typing import Any, NamedTuple, TYPE_CHECKING

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

from version import JP_VERSION  # noqa: E402

if TYPE_CHECKING:
    from collections import abc


APP_NAME = "Rust Drops Miner JP"
REPO_URL = "https://github.com/maco165/rust-drops-miner-jp"
DIST_PATH = Path(ROOT, "dist", APP_NAME)
SYSTEM = {"win32": "windows", "darwin": "macos"}.get(sys.platform, sys.platform)
SCRIPT = "bat" if sys.platform == "win32" else "sh"
# GitHub replaces spaces in the names of released files, and the main version already has the one without 'Kick'
ARCHIVE_PATH = Path(ROOT, "dist", f"{APP_NAME.replace(' ', '-')}-Kick-v{JP_VERSION}-{SYSTEM}" + (
    # a ZIP file made in here wouldn't keep the permission to run
    ".zip" if sys.platform == "win32" else f"-{platform.machine()}.tar.gz"
))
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
Rust Drops Miner JP (Kick 入りの試験版) に同梱しているもの

使い方と注意 (使うと、Twitch と Kick のアカウントが停止されるおそれがあります):
{repo_url}/tree/kick

このツール自身のコードは MIT License です (LICENSE.txt)。
実行ファイルと _internal フォルダには、下の一覧の部品が入っています。AGPL-3.0 の zendriver を含むため、その全体を AGPL-3.0 の条件で配布します。
それぞれのライセンスの本文は、licenses フォルダにあります。


■ ソースの場所

{repo_url}/tree/{commit}

setup_env.{script} と tools の build.{script} を順に実行すると、一覧の版の部品で作り直せます。部品を、手を加えた版に替えて作ることもできます。


■ 同梱している部品
"""


class Component(NamedTuple):
    name: str
    version: str
    license: str
    source_url: str
    texts: dict[str, bytes]


def check_system() -> None:
    if sys.platform == "darwin":
        sys.exit("Packing on macOS isn't supported yet - the archive would be missing the .app folder.")
    elif sys.platform == "linux" and platform.freedesktop_os_release().get("ID") != "ubuntu":
        sys.exit("Packing on Linux only works on Ubuntu - there'd be no links to the source code.")


def bundled_files(node: Any) -> abc.Iterator[Path]:
    if not isinstance(node, (list, tuple)):
        return
    if len(node) == 3 and all(isinstance(item, str) for item in node):
        # (name inside the executable, source path, type)
        # links only point at other files that are inside too
        if node[1] not in ('', '-') and node[2] != "SYMLINK":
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


def is_from_python(path: Path) -> bool:
    if sys.platform != "linux":
        return path.is_relative_to(sys.base_prefix)
    # it can be in /usr, just like the libraries of everything else
    return (
        path.is_relative_to(sysconfig.get_path("stdlib"))
        or path.name == sysconfig.get_config_var("INSTSONAME")
    )


def bundled_packages() -> tuple[list[metadata.Distribution], list[Component]]:
    """Returns what comes from PyPI, and what comes from the system."""
    owners = {
        normcase(dist.locate_file(file)): dist
        for dist in metadata.distributions()
        for file in dist.files or ()
    }
    packages: dict[str, metadata.Distribution] = {}
    others: set[Path] = set()
    for toc_path in TOC_PATHS:
        for path in bundled_files(ast.literal_eval(toc_path.read_text(encoding="utf8"))):
            if (dist := owners.get(normcase(path))) is not None:
                packages[dist.name] = dist
            elif (
                "site-packages" in path.parts
                or path.is_relative_to(sys.prefix)  # env is inside of ROOT
                or not (path.is_relative_to(ROOT) or is_from_python(path))
            ):
                others.add(path)
    system: list[Component] = []
    if sys.platform == "linux":
        system, others = system_packages(others)
    if others:
        sys.exit('\n'.join([
            "These files are inside the executable, but it's not known who made them:",
            *sorted(map(str, others)),
        ]))
    return sorted(packages.values(), key=lambda dist: dist.name.lower()), system


def system_packages(paths: set[Path]) -> tuple[list[Component], set[Path]]:
    """Finds out what the libraries of the system belong to. Only for Ubuntu."""
    def ask(*command: str) -> str | None:
        result = subprocess.run(command, capture_output=True, encoding="utf8")
        return result.stdout.strip() if result.returncode == 0 else None

    names: set[str] = set()
    unknown: set[Path] = set()
    for path in paths:
        # /lib is just a link to /usr/lib, and packages use either of these
        for candidate in (str(path), str(path.resolve()), str(path).removeprefix("/usr")):
            owners = [
                line for line in (ask("dpkg", "-S", candidate) or '').splitlines()
                # these say that a package replaces a file of another one
                if not line.startswith("diversion by ")
            ]
            if owners:
                names.add(owners[0].partition(": ")[0].partition(", ")[0])
                break
        else:
            unknown.add(path)
    components: list[Component] = []
    for name in sorted(names):
        details = ask("dpkg-query", "-W", "-f", "${Version}\t${source:Package}\t${source:Version}", name)
        if details is None:
            sys.exit(f"There's no information about the package: {name}")
        version, source, source_version = details.split('\t')
        name = name.partition(':')[0]
        path = Path("/usr/share/doc", name, "copyright")
        text = path.read_text(encoding="utf8", errors="replace") if path.exists() else ''
        licenses = sorted(set(re.findall(r"^License: *(\S.*?)\s*$", text, re.M)), key=str.lower)
        texts = {"copyright": path.read_bytes()} if text else {}
        # these are only mentioned in there, instead of being included
        for common in sorted(set(re.findall(r"/usr/share/common-licenses/([\w.+-]*\w)", text))):
            if (common_path := Path("/usr/share/common-licenses", common)).exists():
                texts[f"common-licenses/{common}"] = common_path.read_bytes()
        components.append(Component(
            name,
            version,
            ", ".join(licenses[:6]) or "本文を見てください",
            f"https://launchpad.net/ubuntu/+source/{source}/{source_version}",
            texts,
        ))
    return components, unknown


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


def python_license() -> bytes:
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    for folder in (Path(sys.base_prefix), Path(sys.base_prefix, "lib", version)):
        if (path := folder / "LICENSE.txt").exists():
            return path.read_bytes()
    return b''


def write_archive(files: dict[str, Path | bytes]) -> None:
    if ARCHIVE_PATH.suffix == ".zip":
        with zipfile.ZipFile(ARCHIVE_PATH, 'w', zipfile.ZIP_DEFLATED) as archive:
            for name, content in files.items():
                if isinstance(content, bytes):
                    archive.writestr(name, content)
                else:
                    archive.write(content, name)
        return

    def anonymous(info: tarfile.TarInfo) -> tarfile.TarInfo:
        # nobody else needs to know the name of the user who made it
        info.uid = info.gid = 0
        info.uname = info.gname = ''
        return info

    with tarfile.open(ARCHIVE_PATH, "w:gz") as archive:
        for name, content in files.items():
            if isinstance(content, bytes):
                info = tarfile.TarInfo(name)
                info.size, info.mode, info.mtime = len(content), 0o644, int(time.time())
                archive.addfile(info, io.BytesIO(content))
            else:
                archive.add(content, name, recursive=False, filter=anonymous)


def main() -> None:
    check_system()
    # an archive from an earlier run can't be mistaken for the current one, if anything fails
    ARCHIVE_PATH.unlink(missing_ok=True)
    if git("status", "--porcelain"):
        sys.exit("Commit the changes first - the archive has to point at the exact source code.")
    if "--check" in sys.argv[1:]:
        return
    check_dist()
    commit = git("rev-parse", "HEAD")
    python_version = platform.python_version()
    more = "本文に、OpenSSL・Tcl/Tk・libffi・bzip2 などの分も入っています。" if sys.platform == "win32" else ''
    components = [Component(
        "Python",
        python_version,
        f"PSF License ({more}Python が取り込んだほかのコードの分は "
        f"https://docs.python.org/{python_version.rpartition('.')[0]}/license.html にあります)",
        f"https://www.python.org/downloads/release/python-{python_version.replace('.', '')}/",
        {"LICENSE.txt": text} if (text := python_license()) else {},
    )]
    packages, system = bundled_packages()
    for dist in packages:
        source_url = SOURCE_URLS.get(
            dist.name, "https://pypi.org/project/{name}/{version}/#files"
        ).format(name=dist.name, version=dist.version)
        components.append(Component(
            dist.name, dist.version, license_name(dist), source_url, license_texts(dist)
        ))
    components.extend(system)
    if missing := [item.name for item in components if not (item.license and item.texts)]:
        sys.exit(f"No license found for: {', '.join(missing)}")

    notice = NOTICE.format(repo_url=REPO_URL, commit=commit, script=SCRIPT)
    files: dict[str, Path | bytes] = {
        f"{APP_NAME}/{path.relative_to(DIST_PATH).as_posix()}": path
        for path in sorted(DIST_PATH.rglob('*'))
    }
    files[f"{APP_NAME}/LICENSE.txt"] = ROOT / "LICENSE"
    for name, version, license, source_url, texts in components:
        notice += f"\n{name} {version}\n  ライセンス: {license}\n  ソース: {source_url}\n"
        # versions of Ubuntu's packages can have characters that Windows doesn't allow
        folder = re.sub(r"[^\w.+-]", "_", f"{name}-{version}")
        for path, text in texts.items():
            files[f"{APP_NAME}/licenses/{folder}/{path}"] = text
    files[f"{APP_NAME}/THIRD-PARTY-LICENSES.txt"] = notice.encode("utf-8-sig")
    write_archive(files)
    print(f"Packed {len(components)} components into: {ARCHIVE_PATH}")
    if not git("branch", "--remotes", "--contains", commit):
        print("NOTE: This commit isn't pushed yet - the link to the source code won't work.")


if __name__ == "__main__":
    main()
