from __future__ import annotations

import hashlib
import io
import tarfile
from pathlib import Path

import pytest

from vocab_vacuum.build import (
    MEDIAPIPE_MEMBERS,
    PYODIDE_FILES,
    VendorPaths,
    _download,
    _extract_mediapipe,
    _replace_directory,
    build_site,
    loader_source,
)


class Response(io.BytesIO):
    def __enter__(self) -> Response:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


class Opener:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.calls = 0

    def __call__(self, _url: str, *, timeout: int) -> Response:
        assert timeout == 120
        self.calls += 1
        return Response(self.payload)


def test_download_verifies_hash_and_reuses_valid_cache(tmp_path: Path) -> None:
    payload = b"verified runtime"
    digest = hashlib.sha256(payload).hexdigest()
    destination = tmp_path / "cache" / "runtime.wasm"
    opener = Opener(payload)

    _download("https://example.test/runtime", destination, digest, opener=opener)
    _download("https://example.test/runtime", destination, digest, opener=opener)

    assert destination.read_bytes() == payload
    assert opener.calls == 1


def test_download_rejects_wrong_hash_without_installing_file(tmp_path: Path) -> None:
    destination = tmp_path / "runtime.wasm"

    with pytest.raises(RuntimeError, match="checksum mismatch"):
        _download(
            "https://example.test/runtime",
            destination,
            "0" * 64,
            opener=Opener(b"tampered"),
        )

    assert not destination.exists()


def test_mediapipe_extraction_selects_only_locked_runtime_members(tmp_path: Path) -> None:
    archive = tmp_path / "vision.tgz"
    with tarfile.open(archive, "w:gz") as package:
        for member in MEDIAPIPE_MEMBERS:
            payload = member.encode()
            info = tarfile.TarInfo(f"package/{member}")
            info.size = len(payload)
            package.addfile(info, io.BytesIO(payload))
        extra = b"do not extract"
        info = tarfile.TarInfo("package/unrelated.txt")
        info.size = len(extra)
        package.addfile(info, io.BytesIO(extra))

    destination = tmp_path / "vision"
    _extract_mediapipe(archive, destination)

    assert all(
        (destination / member).read_bytes() == member.encode() for member in MEDIAPIPE_MEMBERS
    )
    assert not (destination / "unrelated.txt").exists()


def test_loader_warms_python_without_starting_camera_and_registers_required_bridge() -> None:
    source = loader_source("vocab_vacuum-1.0.0-py3-none-any.whl")

    assert 'import(assetUrl("pyodide/pyodide.mjs"))' in source
    assert 'import(assetUrl("vision/vision_bundle.mjs"))' in source
    assert 'registerJsModule("vocab_vacuum_bridge"' in source
    assert "proxy.getBuffer()" in source
    assert "buffer.release()" in source
    assert "main(auto_start=False)" in source
    assert "from vocab_vacuum.main import start\\nstart()" in source
    assert "requestIdleCallback" in source
    assert "connection?.saveData" in source
    assert 'connection.effectiveType !== "4g"' in source
    assert 'startButton.addEventListener("click"' in source
    assert "vocab_vacuum-1.0.0-py3-none-any.whl" in source


def test_pyodide_manifest_contains_every_local_bootstrap_file() -> None:
    assert set(PYODIDE_FILES) == {
        "pyodide.mjs",
        "pyodide.asm.mjs",
        "pyodide.asm.wasm",
        "python_stdlib.zip",
        "pyodide-lock.json",
    }


def fake_vendor(root: Path) -> VendorPaths:
    pyodide = root / "vendor" / "pyodide"
    vision = root / "vendor" / "vision"
    model = root / "vendor" / "model.task"
    pyodide.mkdir(parents=True)
    (vision / "wasm").mkdir(parents=True)
    for name in PYODIDE_FILES:
        (pyodide / name).write_bytes(name.encode())
    for name in MEDIAPIPE_MEMBERS:
        path = vision / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
    model.write_bytes(b"model")
    return VendorPaths(pyodide, vision, model)


def test_build_site_composes_relocatable_static_output(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "public").mkdir()
    (tmp_path / "index.html").write_text("<html>site</html>", encoding="utf-8")
    (tmp_path / "src" / "styles.css").write_text("body{}", encoding="utf-8")
    (tmp_path / "public" / "_headers").write_text("headers", encoding="utf-8")
    vendor = fake_vendor(tmp_path)

    def wheel_builder(_root: Path, output: Path) -> Path:
        output.mkdir(parents=True)
        wheel = output / "vocab_vacuum-1.0.0-py3-none-any.whl"
        wheel.write_bytes(b"wheel")
        return wheel

    output = build_site(tmp_path, vendor=vendor, wheel_builder=wheel_builder)

    assert output == tmp_path / "dist"
    assert (output / "index.html").read_text(encoding="utf-8") == "<html>site</html>"
    assert (output / "loader.js").is_file()
    wheel_hash = hashlib.sha256(b"wheel").hexdigest()[:12]
    wheel_name = f"vocab_vacuum-1.0.0-1{wheel_hash}-py3-none-any.whl"
    assert (output / wheel_name).read_bytes() == b"wheel"
    assert wheel_name in (output / "loader.js").read_text(encoding="utf-8")
    assert (output / "pyodide" / "pyodide.asm.wasm").is_file()
    assert (output / "pyodide" / "pyodide.asm.mjs").is_file()
    assert (output / "wasm" / "vision_wasm_internal.wasm").is_file()
    assert (output / "vision" / "vision_bundle.mjs").is_file()
    assert (output / "vision" / "vision_bundle_mjs.js.map").is_file()
    assert (output / "models" / "hand_landmarker.task").read_bytes() == b"model"


def test_build_directory_replacement_rejects_broad_targets(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()

    with pytest.raises(ValueError, match="unsafe build destination"):
        _replace_directory(tmp_path / "anything", source, tmp_path)
