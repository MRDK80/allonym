"""Network TEMP refusal at the image and PDF scan intake boundaries."""

import json
import sys
import tempfile
from pathlib import Path

import pytest

from allonym import DetectionError, GatewayConfig, ImageOCRConfig, PrivacyGateway
from allonym.local_ocr_temp import (
    OCRTempError,
    _linux_mount_is_local,
    require_local_ocr_temp,
)
from allonym.local_worker import LocalWorkerError, run_local_worker
from tests.conftest import run_cli

_NETWORK = "//synthetic-host/synthetic-share"
_READERS = ("allonym.image_ocr.read_image_input", "allonym.pdf_scan_ocr._read_scan")


def _block_if_intake_started(*_args: object) -> None:
    pytest.fail("Network TEMP reached intake.")


@pytest.fixture
def config(tmp_path: Path) -> ImageOCRConfig:
    digest = "0" * 64
    return ImageOCRConfig(tmp_path / "engine.exe", tmp_path, digest, digest, digest)


@pytest.mark.parametrize("kind", ("image", "pdf-scan"))
def test_cli_refuses_network_temp_before_intake(
    kind: str, config: ImageOCRConfig, tmp_path: Path,
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_file = tmp_path / "ocr.json"
    config_file.write_text(
        json.dumps({field: str(value) for field, value in vars(config).items()}),
        encoding="utf-8",
    )
    out = tmp_path / "out"
    monkeypatch.setenv("TEMP", _NETWORK)
    for reader in _READERS:
        monkeypatch.setattr(reader, _block_if_intake_started)

    code = run_cli(
        f"prepare-{kind}", str(tmp_path / "synthetic.pdf"),
        "--ocr-config", str(config_file), "--out", str(out),
    )
    captured = capsys.readouterr()
    assert code == 3 and not out.exists()
    assert "local temporary directory" in captured.err
    assert _NETWORK not in captured.err and captured.out == ""


@pytest.mark.parametrize("kind", ("image", "pdf-scan"))
def test_library_refuses_network_temp_before_intake(
    kind: str, config: ImageOCRConfig, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "workspace"
    gateway = PrivacyGateway(GatewayConfig(workspace_dir=workspace))
    source = tmp_path / "synthetic.pdf"
    monkeypatch.setenv("TEMP", _NETWORK)
    for reader in _READERS:
        monkeypatch.setattr(reader, _block_if_intake_started)
    with pytest.raises(DetectionError, match="local temporary directory") as error:
        if kind == "image":
            gateway.prepare_image(source, ocr=config, review=lambda _: True)
        else:
            gateway.prepare_pdf_scan(source, config=config, review=lambda _: True)
    assert error.value.status == "BLOCKED"
    assert _NETWORK not in str(error.value)
    assert not workspace.exists()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux mountinfo paths")
def test_mount_classification_uses_longest_component_prefix() -> None:
    mounts = "\n".join((
        "1 0 8:1 / / rw - ext4 /dev/example rw",
        r"2 1 0:10 / /mnt/share\040name rw - nfs synthetic:share rw",
        r"3 2 0:11 / /mnt/share\040name/scratch rw - tmpfs tmpfs rw",
        "4 1 0:12 / /mnt/unknown rw - fuse.somebox synthetic rw",
    ))
    assert not _linux_mount_is_local(Path("/mnt/share name/private"), mounts)
    assert _linux_mount_is_local(Path("/mnt/share name/scratch/project"), mounts)
    assert _linux_mount_is_local(Path("/mnt/share name-sibling"), mounts)
    assert not _linux_mount_is_local(Path("/mnt/unknown/temp"), mounts)
    stacked = mounts + "\n4 1 0:12 / / rw - cifs synthetic rw"
    assert not _linux_mount_is_local(Path("/tmp"), stacked)


def test_local_override_does_not_probe_tempfile_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tempfile, "tempdir", None)
    for variable in ("TMPDIR", "TEMP", "TMP"):
        monkeypatch.setenv(variable, str(tmp_path))
    monkeypatch.setattr(tempfile, "gettempdir", _block_if_intake_started)
    assert require_local_ocr_temp() == tmp_path.resolve()


def test_cached_network_root_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tempfile, "tempdir", _NETWORK)
    with pytest.raises(OCRTempError, match="local temporary directory"):
        require_local_ocr_temp()


def test_worker_uses_checked_directory_for_stdin_and_child_temp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TEMP", _NETWORK)
    result = run_local_worker(
        [sys.executable, "-c", (
            "import json, os, sys; "
            "assert sys.stdin.buffer.read() == b'synthetic'; "
            "print(json.dumps([os.getcwd()] + "
            "[os.environ[k] for k in ('TMPDIR', 'TEMP', 'TMP')]))"
        )],
        b"synthetic", timeout=5, limit=4096, failure="worker failed",
        workspace_prefix="test-ocr-", temp_root=tmp_path,
    )
    folder, *overrides = json.loads(result)
    assert Path(folder).resolve().parent == tmp_path.resolve()
    assert overrides == [folder] * 3
    assert list(tmp_path.iterdir()) == []


def test_workspace_budget_includes_worker_input_and_scratch(tmp_path: Path) -> None:
    worker = [
        sys.executable, "-B", "-c",
        "from pathlib import Path; Path('scratch').write_bytes(b'data'); print('ok')",
    ]
    result = run_local_worker(
        worker, b"x", timeout=5, limit=1024, failure="worker failed",
        workspace_prefix="test-ocr-", temp_root=tmp_path, workspace_limit=5,
    )
    assert result.splitlines() == [b"ok"]
    with pytest.raises(LocalWorkerError, match="worker failed"):
        run_local_worker(
            worker, b"x", timeout=5, limit=1024, failure="worker failed",
            workspace_prefix="test-ocr-", temp_root=tmp_path, workspace_limit=4,
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(sys.platform != "linux", reason="Linux mountinfo simulation")
def test_temp_link_to_network_mount_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    mount = tmp_path / "mount"
    mount.mkdir()
    link = tmp_path / "link"
    link.symlink_to(mount, target_is_directory=True)
    actual_read = Path.read_text

    def fake_mountinfo(path: Path, **options: str) -> str:
        if path == Path("/proc/self/mountinfo"):
            return (
                "1 0 8:1 / / rw - ext4 /dev/example rw\n"
                f"2 1 0:10 / {mount.resolve()} rw - cifs synthetic rw\n"
            )
        return actual_read(path, **options)

    monkeypatch.setattr(Path, "read_text", fake_mountinfo)
    monkeypatch.setenv("TEMP", str(link))
    with pytest.raises(OCRTempError, match="local temporary directory"):
        require_local_ocr_temp()
    assert list(mount.iterdir()) == []
