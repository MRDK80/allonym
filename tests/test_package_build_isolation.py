"""Regression checks for build gate directory ownership and checkout selection."""

from pathlib import Path

import pytest
from tools import verify_package_build as build_gate


@pytest.fixture
def synthetic_checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    checkout = tmp_path / "checkout"
    init_path = checkout / build_gate.INIT_RELPATH
    init_path.parent.mkdir(parents=True)
    init_path.write_text('__version__ = "1.2.3"\n', encoding="utf-8")
    monkeypatch.setattr(
        build_gate, "__file__", str(checkout / "tools/verify_package_build.py")
    )
    monkeypatch.chdir(checkout)
    return checkout


@pytest.mark.parametrize("mode", ["normal", "boundary"])
@pytest.mark.parametrize("fails", [False, True], ids=["success", "failure"])
def test_build_preserves_previous_results(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_checkout: Path,
    mode: str,
    fails: bool,
) -> None:
    parent = tmp_path / "builds"
    release_path = parent / f"{build_gate.BUILD_DIR_PREFIX}-{mode}"
    argv = ["--temp-root", str(parent)]
    if mode == "boundary":
        argv.extend(["--setuptools-pin", "77.0.3"])
    runs: list[Path] = []
    license_path = "synthetic.dist-info/licenses/LICENSE"

    def fake_build(root: Path, source: Path, *args: object) -> Path:
        assert source == synthetic_checkout
        runs.append(root)
        outdir = root / "dist"
        outdir.mkdir()
        (outdir / "synthetic.whl").write_bytes(
            b"first build" if len(runs) == 1 else b"retry"
        )
        (outdir / "synthetic.tar.gz").write_bytes(b"synthetic sdist")
        if fails and len(runs) == 2:
            raise build_gate.BuildGateError("synthetic build failure")
        return outdir

    def noop(*args: object, **kwargs: object) -> None:
        pass

    monkeypatch.setattr(build_gate, "run", lambda *args, **kwargs: "")
    monkeypatch.setattr(build_gate, "source_copy", lambda root, dest: root)
    monkeypatch.setattr(build_gate, f"build_{mode}", fake_build)
    monkeypatch.setattr(build_gate, "verify_sdist_license", lambda path: "LICENSE")
    monkeypatch.setattr(build_gate, "verify_artifact_contents", noop)
    monkeypatch.setattr(build_gate, "verify_public_metadata", noop)
    monkeypatch.setattr(
        build_gate, "wheel_facts", lambda path: build_gate.WheelFacts(
            "setuptools (77.0.3)", "1.2.3", "MIT", ("LICENSE",), (), (),
            (license_path,), license_path,
        ),
    )
    monkeypatch.setattr(
        build_gate, "probe_clean_venv",
        lambda *args: {
            "version": "1.2.3", "metadata": "1.2.3", "module_file": "synthetic",
        },
    )

    assert build_gate.main(argv) == 0
    assert runs == [release_path]
    marker = release_path / "keep.txt"
    marker.write_bytes(b"previous result")
    unrelated = parent / "keep.txt"
    unrelated.write_bytes(b"caller owns this file")

    if fails:
        with pytest.raises(build_gate.BuildGateError, match="synthetic build failure"):
            build_gate.main(argv)
    else:
        assert build_gate.main(argv) == 0

    assert marker.is_file(), "rerun deleted the prior build's marker"
    assert marker.read_bytes() == b"previous result"
    assert unrelated.read_bytes() == b"caller owns this file"
    assert (release_path / "dist/synthetic.whl").read_bytes() == b"first build"
    assert (release_path / "dist/synthetic.tar.gz").read_bytes() == b"synthetic sdist"
    first, second = runs
    assert second != first
    assert second.parent == parent
    if fails:
        assert not second.exists()
    else:
        assert (second / "dist/synthetic.whl").read_bytes() == b"retry"


def test_build_uses_script_checkout_from_other_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, synthetic_checkout: Path,
) -> None:
    other = tmp_path / "other-checkout"
    decoy = other / build_gate.INIT_RELPATH
    decoy.parent.mkdir(parents=True)
    decoy.write_text('__version__ = "9.9.9"\n', encoding="utf-8")
    monkeypatch.chdir(other)

    def fake_tree_state(root: Path) -> list[str]:
        assert root == synthetic_checkout
        raise build_gate.BuildGateError("synthetic checkout confirmed")

    monkeypatch.setattr(build_gate, "tree_state", fake_tree_state)
    parent = tmp_path / "builds"
    with pytest.raises(build_gate.BuildGateError, match="synthetic checkout confirmed"):
        build_gate.main(["--temp-root", str(parent)])
    assert list(parent.iterdir()) == []
