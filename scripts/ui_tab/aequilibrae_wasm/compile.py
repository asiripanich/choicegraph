"""AequilibraE for a browser tab: a zip that the tab's Python unpacks (../roads.py has the example that uses it).

Its makers publish none for browsers, so this compiles their source package with Emscripten, the compiler that Pyodide is made with. Beside
this file are the three lines that differ, all because a whole number that counts has 32 bits in a tab, and a header that stands in for
OpenMP's: there is one thread. It takes a minute on four cores, after a download of 390 MB. The zip is kept in the cache until a file of
this folder changes.

What AequilibraE imports and a tab has not is in ../browser_replacements.py (`roads`).
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "benchmarks" / "aequilibrae"))
from network import fetch  # it compares checksums

# what the zip needs of Pyodide's own packages, and is loaded with the first step that assigns (worker.js)
PACKAGES = ("pandas", "scipy", "cysignals", "tqdm", "packaging")

VERSION = "2.0.0"
PYTHON = "cpython-314-wasm32-emscripten"  # what the Python of build.PYODIDE calls its compiled modules
PYPI = "https://files.pythonhosted.org/packages"
# The compiler and the headers have to be those that build.PYODIDE was made with
SOURCES = {
    f"aequilibrae-{VERSION}.tar.gz": (
        f"{PYPI}/source/a/aequilibrae",
        "b0c1bb36553c2c7b75fc118ae036d2c184f0a71457fef520b1a4b08fbdc5cfeb",
    ),
    "openmatrix-0.4.0-py3-none-any.whl": (
        f"{PYPI}/py3/o/openmatrix",
        "19e1d23958d9df3f289b1f9a14b31dd86d1b81b1653983ad44ef5b4b93ef42ec",
    ),
    "xbuildenv-314.0.8.tar.bz2": (
        "https://github.com/pyodide/pyodide/releases/download/314.0.8",
        "4dc1904011077281827f607c59aa0547e08ad26f307a4c7ab7382d6c95ed3cd9",
    ),
    "cysignals-1.12.3-cp314-cp314-pyemscripten_2026_0_wasm32.whl": (  # its Cython declarations
        "https://cdn.jsdelivr.net/pyodide/v314.0.8/full",
        "caad2623e6c7f8642fa2a93c6e56df6f5fafe1102cb2b0c6356c91086604606a",
    ),
    "wasm-binaries.tar.xz": (  # Emscripten 5.0.3, as emsdk fetches it
        "https://storage.googleapis.com/webassembly/emscripten-releases-builds/linux/065bfade0ee2c02138b83cb10049d8be95e146b6",
        "7ae996db24911edc535cccf069fb8a3ed63e8dac7abe58e758431abfe3255165",
    ),
}
PYTHON_HEADERS = "xbuildenv/pyodide-root/cpython/installs/python-3.14.2/include/python3.14"
FLAGS = ("-O2", "-g0", "-fPIC", "-std=c++17", "-fwasm-exceptions", "-sSUPPORT_LONGJMP=wasm", "-DNDEBUG", "-DCYTHON_USE_SYS_MONITORING=0")  # fmt: skip
UNUSED = ("examples/", "reference_files/", "distribution/cython/", "route_choice/route_choice_set")  # by our steps


def compiled(cache: Path) -> Path:
    """The zip, from `cache` when what it is made of has not changed since."""
    key = hashlib.sha256()
    for file in sorted(HERE.glob("*.*")):
        key.update(file.read_bytes())
    out = cache / f"aequilibrae-{VERSION}-{key.hexdigest()[:16]}.zip"
    if out.is_file():
        return out
    if sys.platform != "linux":
        raise SystemExit("AequilibraE is compiled for the tab on Linux only")
    files = {}
    for name, (source, sha256) in SOURCES.items():
        files |= fetch(cache, source, {name: sha256})
    archive, matrices, headers, signals, compiler = (files[name] for name in SOURCES)
    with tempfile.TemporaryDirectory(prefix="choicegraph-aequilibrae-") as folder:
        work = Path(folder).resolve()
        # tar itself unpacks these: Python takes minutes for the compiler
        for file, *parts in ((archive,), (compiler,), (headers, PYTHON_HEADERS)):
            subprocess.run(["tar", "xf", str(file), "-C", str(work), *parts], check=True)
        with zipfile.ZipFile(signals) as wheel:
            wheel.extractall(work / "signals")
        source = work / f"aequilibrae-{VERSION}"
        for patch in sorted(HERE.glob("*.patch")):
            subprocess.run(["git", "apply", str(patch)], cwd=source, check=True)
        modules = _modules(source / "src", work)
        made = work / "made.zip"
        with zipfile.ZipFile(made, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for name, file in _parts(source / "src", modules):
                z.write(file, name)
            z.write(source / "LICENSE.TXT", "aequilibrae/LICENSE.TXT")
            version = (source / "src" / "aequilibrae" / "_version.py.in").read_text(
                encoding="utf-8"
            )  # meson fills it in
            z.writestr("aequilibrae/_version.py", version.replace("@PROJECT_VERSION@", VERSION))
            with zipfile.ZipFile(matrices) as wheel:
                for name in wheel.namelist():
                    z.writestr(name, wheel.read(name))
        shutil.copy(made, out.with_suffix(".part"))
        out.with_suffix(".part").replace(out)
    return out


def _modules(source: Path, work: Path) -> dict[str, Path]:
    """Every Cython module of AequilibraE, compiled: {its place in the package: the file}."""
    config = work / "emscripten.cfg"
    at = {"LLVM_ROOT": work / "install" / "bin", "BINARYEN_ROOT": work / "install", "NODE_JS": shutil.which("node"), "CACHE": work / "cache"}  # fmt: skip
    config.write_text("".join(f"{name} = {str(value)!r}\n" for name, value in at.items()), encoding="utf-8")
    env = {**os.environ, "EM_CONFIG": str(config)}
    em = str(work / "install" / "emscripten" / "em++")
    package = source / "aequilibrae"
    cpp = [package / part / "cpp" for part in ("matrix", "routing", "utils")]
    signals = work / "signals"  # named to Cython, which would otherwise take those installed beside it
    headers = [f"-I{f}" for f in (work / PYTHON_HEADERS, HERE, *cpp, signals / "cysignals")]
    objects = work / "objects"
    objects.mkdir()

    def done(*command: object) -> None:
        went = subprocess.run([str(part) for part in command], capture_output=True, text=True, env=env)
        if went.returncode:
            raise SystemExit(f"{' '.join(map(str, command))}\n{went.stderr[-3000:]}")

    def one(pyx: Path) -> tuple[str, Path]:
        inside = pyx.relative_to(source)
        name = ".".join(inside.with_suffix("").parts)
        code, compiled, module = (objects / f"{name}.{end}" for end in ("cpp", "o", "so"))
        done(
            sys.executable,
            "-m",
            "cython",
            "-3",
            "--cplus",
            "-I",
            signals,
            "-I",
            source,
            "--module-name",
            name,
            pyx,
            "-o",
            code,
        )
        done(em, *FLAGS, *headers, "-c", code, "-o", compiled)
        exported = f"-sEXPORTED_FUNCTIONS=_PyInit_{pyx.stem}"
        done(em, *FLAGS, "-sSIDE_MODULE=2", exported, "-sWASM_BIGINT", compiled, "-o", module)
        return inside.with_suffix(f".{PYTHON}.so").as_posix(), module

    done(em, "--version")  # makes its settings once, before several start
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        return dict(pool.map(one, sorted(p for p in source.rglob("*.pyx") if _used(p.relative_to(package).as_posix()))))


def _used(inside: str) -> bool:
    return not inside.startswith(UNUSED)


def _parts(source: Path, modules: dict[str, Path]) -> Iterable[tuple[str, Path]]:
    """What the zip has of the package: its Python, its settings and the compiled modules."""
    package = source / "aequilibrae"
    for file in sorted(package.rglob("*")):
        inside = file.relative_to(package).as_posix()
        if file.suffix in (".py", ".yml") and (_used(inside) or file.name == "__init__.py"):
            yield f"aequilibrae/{inside}", file
    yield from sorted(modules.items())
