"""Offline release-document checks use the release version, not language parity."""

from pathlib import Path

import pytest
from tools import release_docs as guard
from tools.verify_installation_docs import SOURCE

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.2.3rc1"


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """Keep the real command layout, including old versions in upgrade examples."""
    (tmp_path / "docs").mkdir()
    guide = (ROOT / "docs/INSTALLATION.md").read_text("utf-8")
    current = SOURCE.findall(guide)[0].removeprefix("allonym==")
    for suffix in (".md", ".ru.md"):
        for stem in ("README", "docs/INSTALLATION"):
            file = stem + suffix
            text = (ROOT / file).read_text("utf-8").replace(current, VERSION)
            (tmp_path / file).write_text(text, encoding="utf-8")
    return tmp_path


def test_prior_release_is_allowed_only_as_history(source: Path) -> None:
    guard.verify_release_docs(source, VERSION)
    with pytest.raises(guard.ReleaseDocsError):
        guard.verify_release_docs(source, "1.2.3")


@pytest.mark.parametrize("suffix", [".md", ".ru.md"])
@pytest.mark.parametrize(
    ("file", "old", "new"),
    [
        ("README", "allonym==", "allonym==0.0.1"),
        ("README", "pipx install", "# pipx install"),
        ("README", "pipx install", "pipx install allonym\npipx install"),
        ("README", "pipx install", " pipx install allonym==0.5.0\npipx install"),
        ("README", "allonym --help", "python -m pip install allonym==0.7.0"),
        ("README", "project/allonym/", "project/other/"),
        ("README", "releases/tag/v", "releases/tag/v0.1."),
        ("README", "Allonym 1.2.3rc1", "Allonym 1.2.3"),
        ("docs/INSTALLATION", "Source=", "# Source="),
        (
            "docs/INSTALLATION",
            "Source=",
            "python -m pip install Allonym==0.7.0\nSource=",
        ),
        ("docs/INSTALLATION", "$Source =", "$Source = $Other\n$Source ="),
        ("docs/INSTALLATION", '"$Source"', '"different"'),
        ("docs/INSTALLATION", "simple $Source", "simple different"),
        ("docs/INSTALLATION", "pipx install --python", "pipx install old --python"),
        ("docs/INSTALLATION", "cli-windows", "cli-linux"),
        ("docs/INSTALLATION", "allonym[ocr]==", "allonym[ocr]==0."),
        ("docs/INSTALLATION", "allonym[pdf]==", "other[pdf]=="),
        ("docs/INSTALLATION", "releases/tag/v", "releases/tag/v0.1."),
        ("docs/INSTALLATION", "project/allonym/", "project/allonym/0.0.1/"),
    ],
)
def test_one_language_drift(
    source: Path, suffix: str, file: str, old: str, new: str
) -> None:
    path = source / (file + suffix)
    text = path.read_text("utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(guard.ReleaseDocsError):
        guard.verify_release_docs(source, VERSION)


@pytest.mark.parametrize("content", [None, b"\xff", b"x" * (2 * 1024 * 1024 + 1)])
def test_bad_files_do_not_leak_details(source: Path, content: bytes | None) -> None:
    path = source / "README.md"
    if content is None:
        path.unlink()
    else:
        path.write_bytes(content)
    with pytest.raises(guard.ReleaseDocsError) as error:
        guard.verify_release_docs(source, VERSION)
    assert str(path) not in str(error.value)


@pytest.mark.parametrize("name", ["README.md", "docs"])
def test_symlinks_are_refused(source: Path, name: str) -> None:
    path = source / name
    target = path.rename(source / "other")
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip("symlink creation unavailable")
    with pytest.raises(guard.ReleaseDocsError):
        guard.verify_release_docs(source, VERSION)
