"""Release description checks on data-only wheel and sdist fixtures."""

import io
import tarfile
import zipfile
from pathlib import Path

import pytest
from tools.release_docs import ReleaseDocsError
from tools.release_metadata import verify_release_metadata
from tools.verify_package_build import BuildGateError

README = """# Allonym

[Allonym 0.8.0 Beta](https://github.com/MRDK80/allonym/releases/tag/v0.8.0)

<!-- pgw-section: installation -->
## Installation

[`0.8.0` Beta](https://pypi.org/project/allonym/0.8.0/)

```bash
pipx install --python python3.12 --index-url https://pypi.org/simple "allonym==0.8.0"
```

[Русский](README.ru.md)
"""
META = (
    "Metadata-Version: 2.4\nName: allonym\nVersion: 0.8.0\n"
    "Description-Content-Type: text/markdown\n\n" + README
).encode()


def _archives(
    root: Path, sdist_data: bytes, wheel_data: bytes, readme: str = README
) -> tuple[Path, Path, Path, str]:
    (root / "README.md").write_text(readme, encoding="utf-8")
    wheel = root / "synthetic.whl"
    sdist = root / "synthetic.tar.gz"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("allonym-0.8.0.dist-info/METADATA", wheel_data)
    with tarfile.open(sdist, "w:gz") as source:
        for name, data in (
            ("PKG-INFO", sdist_data),
            ("src/allonym.egg-info/PKG-INFO", META),
        ):
            member = tarfile.TarInfo("allonym-0.8.0/" + name)
            member.size = len(data)
            source.addfile(member, io.BytesIO(data))
    return root, sdist, wheel, "0.8.0"


def test_release_metadata_accepts_corrected_pair(tmp_path: Path) -> None:
    verify_release_metadata(*_archives(tmp_path, META.replace(b"\n", b"\r\n"), META))


def test_matching_source_and_artifacts_with_stale_pin_are_rejected(
    tmp_path: Path,
) -> None:
    stale = META.replace(b"allonym==0.8.0", b"allonym==0.7.0")
    readme = README.replace("allonym==0.8.0", "allonym==0.7.0")
    with pytest.raises(ReleaseDocsError):
        verify_release_metadata(*_archives(tmp_path, stale, stale, readme))


@pytest.mark.parametrize("artifact", ["wheel", "sdist"])
@pytest.mark.parametrize(
    "invalid",
    [
        META.replace(b"allonym==0.8.0", b"allonym==0.7.0"),
        META.replace(b"Version: 0.8.0", b"Version: 0.7.0"),
        b"Version: 0.8.0\n" + META,
        b"Description: conflicting\n" + META,
        META.replace(b"text/markdown", b"text/plain"),
        META.split(b"\n\n")[0],
        META + b"\xff",
        META + b"extra text",
    ],
    ids=["stale", "version", "duplicate", "conflict", "type", "empty", "utf8", "drift"],
)
def test_one_bad_description_blocks_release(
    tmp_path: Path, artifact: str, invalid: bytes
) -> None:
    sdist, wheel = (META, invalid) if artifact == "wheel" else (invalid, META)
    with pytest.raises(BuildGateError):
        verify_release_metadata(*_archives(tmp_path, sdist, wheel))


@pytest.mark.parametrize("count", [0, 2])
@pytest.mark.parametrize("artifact", ["wheel", "sdist"])
def test_missing_or_ambiguous_metadata_is_rejected(
    tmp_path: Path, count: int, artifact: str
) -> None:
    source, sdist, wheel, version = _archives(tmp_path, META, META)
    if artifact == "wheel":
        with zipfile.ZipFile(wheel, "w") as archive:
            for i in range(count):
                archive.writestr(f"package{i}.dist-info/METADATA", META)
    else:
        with tarfile.open(sdist, "w:gz") as tar:
            for i in range(count):
                member = tarfile.TarInfo(f"package{i}/PKG-INFO")
                member.size = len(META)
                tar.addfile(member, io.BytesIO(META))
    with pytest.raises(BuildGateError, match="expected one"):
        verify_release_metadata(source, sdist, wheel, version)
