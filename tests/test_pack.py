"""
Checks that the archive isn't created when it'd be missing a license, or have unknown files inside.
Everything is made up in a temporary folder - the real build isn't touched.
"""
from __future__ import annotations

import sys
import shutil
import tarfile
import zipfile
import subprocess
from importlib import metadata
from pathlib import Path

import pytest

import pack


@pytest.fixture
def root(tmp_path, monkeypatch) -> Path:
    """A committed project, with a finished build that has a single package inside."""
    root = tmp_path / "project"
    site_packages = root / "env" / "Lib" / "site-packages"
    base = tmp_path / "python"
    dist = root / "dist" / pack.APP_NAME
    files = {
        root / ".gitignore": "/env\n/build\n/dist\n",
        root / "LICENSE": "MIT",
        base / "LICENSE.txt": "PSF",
        site_packages / "demo.py": '',
        site_packages / "demo-1.0.dist-info" / "METADATA": "Name: demo\nVersion: 1.0\nLicense: MIT\n",
        site_packages / "demo-1.0.dist-info" / "RECORD": (
            "demo.py,,\ndemo-1.0.dist-info/METADATA,,\ndemo-1.0.dist-info/licenses/vendor/README,,\n"
        ),
        site_packages / "demo-1.0.dist-info" / "licenses" / "vendor" / "README": "license text",
        dist / f"{pack.APP_NAME}.exe": "exe",
        dist / "_internal" / "demo.py": '',
    }
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf8")
    monkeypatch.setattr(pack, "ROOT", root)
    monkeypatch.setattr(pack, "DIST_PATH", dist)
    monkeypatch.setattr(pack, "ARCHIVE_PATH", root / "dist" / "app.zip")
    monkeypatch.setattr(pack, "COLLECT_PATH", root / "build" / "COLLECT-00.toc")
    monkeypatch.setattr(pack, "TOC_PATHS", [pack.COLLECT_PATH])
    monkeypatch.setattr(pack, "check_system", lambda: None)
    monkeypatch.setattr(sys, "argv", ["pack.py"])
    monkeypatch.setattr(sys, "prefix", str(root / "env"))
    monkeypatch.setattr(sys, "base_prefix", str(base))
    demo = metadata.PathDistribution(site_packages / "demo-1.0.dist-info")
    monkeypatch.setattr(metadata, "distributions", lambda: [demo])
    write_toc([("demo.py", site_packages / "demo.py")])
    for args in (
        ("init", "-q"),
        ("add", "."),
        ("-c", "user.name=test", "-c", "user.email=test@example.com", "commit", "-q", "-m", "test"),
    ):
        subprocess.run(("git", *args), cwd=root, check=True)
    pack.ARCHIVE_PATH.write_text("from an earlier run", encoding="utf8")
    return root


def write_toc(files: list[tuple[str, Path]]) -> None:
    exe_name = f"{pack.APP_NAME}.exe"
    entries = [(exe_name, str(pack.ROOT / "build" / exe_name), "EXECUTABLE")]
    entries.extend((name, str(path), "DATA") for name, path in files)
    pack.COLLECT_PATH.parent.mkdir(exist_ok=True)
    pack.COLLECT_PATH.write_text(repr((entries,)), encoding="utf8")


def test_archive_has_the_whole_folder_and_all_licenses(root):
    pack.main()
    with zipfile.ZipFile(pack.ARCHIVE_PATH) as archive:
        files = {name for name in archive.namelist() if not name.endswith('/')}
    assert files == {
        f"{pack.APP_NAME}/{name}" for name in (
            f"{pack.APP_NAME}.exe",
            "_internal/demo.py",
            "LICENSE.txt",
            "THIRD-PARTY-LICENSES.txt",
            f"licenses/Python-{pack.platform.python_version()}/LICENSE.txt",
            "licenses/demo-1.0/vendor/README",
        )
    }


def test_archive_for_other_systems(root, monkeypatch):
    monkeypatch.setattr(pack, "ARCHIVE_PATH", root / "dist" / "app.tar.gz")
    pack.main()
    with tarfile.open(pack.ARCHIVE_PATH) as archive:
        members = {member.name: member for member in archive.getmembers()}
    assert f"{pack.APP_NAME}/THIRD-PARTY-LICENSES.txt" in members
    assert f"{pack.APP_NAME}/_internal/demo.py" in members
    # it'd be the name of whoever has made it
    assert {(member.uname, member.uid) for member in members.values()} == {("", 0)}


@pytest.mark.skipif(shutil.which("dpkg") is None, reason="needs Ubuntu or Debian")
def test_libraries_of_the_system():
    known = next(Path("/usr/lib").rglob("libz.so.1"))
    components, unknown = pack.system_packages({known, Path("/usr/lib/made-up.so")})
    assert unknown == {Path("/usr/lib/made-up.so")}
    component, = components
    assert component.name == "zlib1g" and component.version in component.source_url
    assert b"zlib" in component.texts["copyright"].lower()


@pytest.mark.parametrize(
    "path", ["env/Scripts/unknown.dll", "env/Lib/site-packages/unknown.dll", "../java/unknown.dll"]
)
def test_stops_on_a_file_of_unknown_origin(root, path):
    (pack.DIST_PATH / "_internal" / "demo.py").rename(pack.DIST_PATH / "_internal" / "unknown.dll")
    write_toc([("unknown.dll", (root / path).resolve())])
    with pytest.raises(SystemExit, match="unknown.dll"):
        pack.main()
    assert not pack.ARCHIVE_PATH.exists()


@pytest.mark.parametrize("path, known", [
    ("/usr/lib/python3.12/json/decoder.py", True),
    ("/usr/lib/x86_64-linux-gnu/libpython3.12.so.1.0", True),
    ("/usr/lib/x86_64-linux-gnu/libz.so.1", False),
    ("/usr/local/lib/libmade-up.so", False),
])
def test_python_of_ubuntu_shares_its_folder(root, monkeypatch, path, known):
    asked: set[Path] = set()
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "base_prefix", "/usr")
    monkeypatch.setattr(pack.sysconfig, "get_path", {"stdlib": "/usr/lib/python3.12"}.get)
    monkeypatch.setattr(pack.sysconfig, "get_config_var", {"INSTSONAME": "libpython3.12.so.1.0"}.get)
    monkeypatch.setattr(pack, "system_packages", lambda paths: (asked.update(paths) or [], set()))
    write_toc([(Path(path).name, Path(path))])
    pack.bundled_packages()
    assert asked == (set() if known else {Path(path)})


@pytest.mark.parametrize("system, release, stops", [
    ("win32", None, False), ("linux", "ubuntu", False), ("linux", "debian", True), ("darwin", None, True)
])
def test_stops_on_systems_that_can_not_be_packed(monkeypatch, system, release, stops):
    monkeypatch.setattr(sys, "platform", system)
    monkeypatch.setattr(pack.platform, "freedesktop_os_release", lambda: {"ID": release})
    if stops:
        pytest.raises(SystemExit, pack.check_system)
    else:
        pack.check_system()


def test_stops_on_a_file_the_build_did_not_make(root):
    (pack.DIST_PATH / "cookies.jar").write_text("made up", encoding="utf8")
    with pytest.raises(SystemExit, match="cookies.jar"):
        pack.main()
    assert not pack.ARCHIVE_PATH.exists()


def test_stops_on_a_package_without_a_license_text(root):
    info_path = root / "env" / "Lib" / "site-packages" / "demo-1.0.dist-info"
    (info_path / "RECORD").write_text("demo.py,,\n", encoding="utf8")
    with pytest.raises(SystemExit, match="No license found for: demo"):
        pack.main()
    assert not pack.ARCHIVE_PATH.exists()


@pytest.mark.parametrize("args", [["--check"], []], ids=["before_build", "after_build"])
def test_stops_on_uncommitted_changes(root, monkeypatch, args):
    monkeypatch.setattr(sys, "argv", ["pack.py", *args])
    (root / "new.py").write_text('', encoding="utf8")
    with pytest.raises(SystemExit, match="Commit the changes first"):
        pack.main()
    assert not pack.ARCHIVE_PATH.exists()
