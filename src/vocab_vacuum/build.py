"""Reproducible Python build, runtime vendoring, and static preview server."""

from __future__ import annotations

import argparse
import hashlib
import http.server
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, Final

PYODIDE_VERSION: Final = "314.0.6"
MEDIAPIPE_VERSION: Final = "1.0.1"
MODEL_VERSION: Final = "float16-v1"

PYODIDE_BASE: Final = f"https://cdn.jsdelivr.net/pyodide/v{PYODIDE_VERSION}/full"
PYODIDE_FILES: Final = {
    "pyodide.mjs": "69e3f6ccec3e14b465df60be577ca62f536251406b9a00cce019eac5252a2495",
    "pyodide.asm.mjs": "2ac5eba365ec12839c75c03b39b3be1dd63b798852cc460b014b52238be042f7",
    "pyodide.asm.wasm": "3a0a00dfeaa348ac20f9ef09904233d32d33f644339662d4af368f8a2010f37a",
    "python_stdlib.zip": "80c5be6babfe03297069703410c3c29404dcf2525d2b128746bae5536f94831f",
    "pyodide-lock.json": "3fdaef09e9e365c85e002737720f8d0ab8f278c1c244a2dde6a37663cf488ad4",
}

MEDIAPIPE_URL: Final = (
    f"https://registry.npmjs.org/@mediapipe/tasks-vision/-/tasks-vision-{MEDIAPIPE_VERSION}.tgz"
)
MEDIAPIPE_SHA256: Final = "ee318eaa3d42230aa10910d114faf2a488c577c4e4d33c7cb04126924aca505f"
MEDIAPIPE_MEMBERS: Final = (
    "vision_bundle.mjs",
    "vision_bundle.mjs.map",
    "wasm/vision_wasm_internal.js",
    "wasm/vision_wasm_internal.wasm",
    "wasm/vision_wasm_module_internal.js",
    "wasm/vision_wasm_module_internal.wasm",
    "wasm/vision_wasm_nosimd_internal.js",
    "wasm/vision_wasm_nosimd_internal.wasm",
)

MODEL_URL: Final = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/1/hand_landmarker.task"
)
MODEL_SHA256: Final = "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"


@dataclass(frozen=True)
class VendorPaths:
    pyodide: Path
    vision: Path
    model: Path


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def vendor_assets(root: Path, *, opener: Any = urllib.request.urlopen) -> VendorPaths:
    """Download pinned runtimes into a hash-verified local cache."""

    cache = root / ".vendor"
    downloads = cache / "downloads"
    pyodide = cache / "pyodide" / PYODIDE_VERSION
    vision = cache / "mediapipe" / MEDIAPIPE_VERSION
    model = cache / "models" / MODEL_VERSION / "hand_landmarker.task"

    for filename, digest in PYODIDE_FILES.items():
        _download(
            f"{PYODIDE_BASE}/{filename}",
            pyodide / filename,
            digest,
            opener=opener,
        )

    archive = downloads / f"tasks-vision-{MEDIAPIPE_VERSION}.tgz"
    _download(MEDIAPIPE_URL, archive, MEDIAPIPE_SHA256, opener=opener)
    _extract_mediapipe(archive, vision)
    _download(MODEL_URL, model, MODEL_SHA256, opener=opener)
    return VendorPaths(pyodide=pyodide, vision=vision, model=model)


def _download(
    url: str,
    destination: Path,
    expected_sha256: str,
    *,
    opener: Any = urllib.request.urlopen,
) -> None:
    if destination.is_file() and _sha256(destination) == expected_sha256:
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    print(f"vendor: {url}")
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as temporary:
        temporary_path = Path(temporary.name)
        try:
            with opener(url, timeout=120) as response:
                shutil.copyfileobj(response, temporary)
        except BaseException:
            temporary_path.unlink(missing_ok=True)
            raise

    actual = _sha256(temporary_path)
    if actual != expected_sha256:
        temporary_path.unlink(missing_ok=True)
        msg = f"checksum mismatch for {url}: expected {expected_sha256}, got {actual}"
        raise RuntimeError(msg)
    temporary_path.replace(destination)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _extract_mediapipe(archive: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as package:
        for relative in MEDIAPIPE_MEMBERS:
            member = package.getmember(f"package/{relative}")
            source = package.extractfile(member)
            if source is None:
                msg = f"MediaPipe archive member is not a file: {relative}"
                raise RuntimeError(msg)
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("wb") as output:
                shutil.copyfileobj(source, output)


def build_site(
    root: Path | None = None,
    *,
    vendor: VendorPaths | None = None,
    wheel_builder: Callable[[Path, Path], Path] | None = None,
) -> Path:
    """Build the complete relocatable static site into ``dist/``."""

    source_root = (root or project_root()).resolve()
    assets = vendor if vendor is not None else vendor_assets(source_root)
    build_wheel = wheel_builder or _build_wheel

    with tempfile.TemporaryDirectory(prefix=".vocab-build-", dir=source_root) as temporary:
        temporary_root = Path(temporary)
        site = temporary_root / "site"
        site.mkdir()
        wheel = build_wheel(source_root, temporary_root / "wheel")

        shutil.copy2(source_root / "index.html", site / "index.html")
        shutil.copy2(source_root / "src" / "styles.css", site / "styles.css")
        shutil.copy2(source_root / "public" / "_headers", site / "_headers")
        wheel_name = _fingerprinted_wheel_name(wheel)
        shutil.copy2(wheel, site / wheel_name)
        (site / "loader.js").write_text(loader_source(wheel_name), encoding="utf-8")

        shutil.copytree(assets.pyodide, site / "pyodide")
        shutil.copytree(assets.vision / "wasm", site / "wasm")
        (site / "vision").mkdir()
        shutil.copy2(assets.vision / "vision_bundle.mjs", site / "vision" / "vision_bundle.mjs")
        shutil.copy2(
            assets.vision / "vision_bundle.mjs.map",
            site / "vision" / "vision_bundle_mjs.js.map",
        )
        (site / "models").mkdir()
        shutil.copy2(assets.model, site / "models" / "hand_landmarker.task")

        destination = source_root / "dist"
        _replace_directory(destination, site, source_root)

    total = sum(path.stat().st_size for path in destination.rglob("*") if path.is_file())
    files = sum(1 for path in destination.rglob("*") if path.is_file())
    print(f"build: {destination} ({files} files, {total / 1_000_000:.1f} MB)")
    return destination


def _fingerprinted_wheel_name(wheel: Path) -> str:
    package, python_tag, abi_tag, platform_tag = wheel.name.rsplit("-", 3)
    build_tag = f"1{_sha256(wheel)[:12]}"
    return f"{package}-{build_tag}-{python_tag}-{abi_tag}-{platform_tag}"


def _build_wheel(root: Path, output: Path) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [sys.executable, "-m", "build", "--wheel", "--outdir", str(output)],
        cwd=root,
        check=True,
    )
    wheels = list(output.glob("*.whl"))
    if len(wheels) != 1:
        msg = f"expected one wheel, found {len(wheels)}"
        raise RuntimeError(msg)
    return wheels[0]


def _replace_directory(destination: Path, source: Path, root: Path) -> None:
    if destination.parent.resolve() != root.resolve() or destination.name != "dist":
        msg = f"refusing to replace unsafe build destination: {destination}"
        raise ValueError(msg)
    if destination.exists():
        shutil.rmtree(destination)
    shutil.move(str(source), destination)


def loader_source(wheel_name: str) -> str:
    """Generate the only first-party JavaScript: a minimal Python runtime loader."""

    template = r"""// Generated by `vocab-vacuum build`; application behavior lives in Python.
const baseUrl = new URL("./", import.meta.url);
const assetUrl = (path) => new URL(path.replace(/^\/+/, ""), baseUrl).href;
const startButton = document.getElementById("start-btn");
const fatalRetry = document.getElementById("fatal-retry");
let initializing = null;
let pyodideRuntime = null;
let startRequested = false;

function showFatal(error) {
  document.getElementById("explainer")?.setAttribute("hidden", "");
  document.getElementById("loading")?.setAttribute("hidden", "");
  const message = document.getElementById("fatal-msg");
  const fatal = document.getElementById("fatal");
  if (message) message.textContent = error?.message || String(error);
  if (fatal) fatal.hidden = false;
  if (startButton) startButton.disabled = false;
  console.error(error);
}

async function initializePython() {
  if (initializing) return initializing;
  initializing = (async () => {
    const [{ loadPyodide }, vision] = await Promise.all([
      import(assetUrl("pyodide/pyodide.mjs")),
      import(assetUrl("vision/vision_bundle.mjs")),
    ]);
    const pyodide = await loadPyodide({ indexURL: assetUrl("pyodide/") });
    pyodide.registerJsModule("vocab_vacuum_bridge", {
      FilesetResolver: vision.FilesetResolver,
      HandLandmarker: vision.HandLandmarker,
      assetUrl,
      bufferView(proxy) {
        const buffer = proxy.getBuffer();
        return { data: buffer.data, release: () => buffer.release() };
      },
    });
    await pyodide.loadPackage(assetUrl("__WHEEL__"));
    await pyodide.runPythonAsync(
      "from vocab_vacuum.main import main\nmain(auto_start=False)"
    );
    pyodideRuntime = pyodide;
  })();
  return initializing;
}

async function startPython() {
  if (startRequested) return initializing;
  startRequested = true;
  if (startButton) startButton.disabled = true;
  const explainer = document.getElementById("explainer");
  const loading = document.getElementById("loading");
  const loadingMessage = document.getElementById("loading-msg");
  if (explainer) explainer.hidden = true;
  if (loading) loading.hidden = false;
  if (loadingMessage) loadingMessage.textContent = "Loading Python runtime";

  await initializePython();
  await pyodideRuntime.runPythonAsync(
    "from vocab_vacuum.main import start\nstart()"
  );
}

function warmPythonWhenIdle() {
  const connection = navigator.connection;
  if (connection?.saveData) return;
  if (connection?.effectiveType && connection.effectiveType !== "4g") return;
  const warm = () => initializePython().catch(showFatal);
  if ("requestIdleCallback" in window) {
    window.requestIdleCallback(warm, { timeout: 1200 });
  } else {
    window.setTimeout(warm, 250);
  }
}

if (new URLSearchParams(window.location.search).has("demo")) {
  startPython().catch(showFatal);
} else if (startButton) {
  startButton.addEventListener("click", (event) => {
    event.stopImmediatePropagation();
    startPython().catch(showFatal);
  }, { once: true });
}
warmPythonWhenIdle();
fatalRetry?.addEventListener("click", () => window.location.reload());
"""
    return template.replace("__WHEEL__", wheel_name)


def serve(directory: Path, host: str, port: int) -> None:
    handler = partial(http.server.SimpleHTTPRequestHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer((host, port), handler)
    print(f"serve: http://{host}:{port} (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def cli(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="vocab-vacuum")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("build", help="build the production static site")
    commands.add_parser("vendor", help="download and verify browser runtimes")
    preview = commands.add_parser("serve", help="build and serve the production site")
    preview.add_argument("--host", default="127.0.0.1")
    preview.add_argument("--port", type=int, default=5173)
    arguments = parser.parse_args(argv)

    root = project_root()
    if arguments.command == "vendor":
        vendor_assets(root)
    elif arguments.command == "serve":
        serve(build_site(root), str(arguments.host), int(arguments.port))
    else:
        build_site(root)


if __name__ == "__main__":
    cli()
