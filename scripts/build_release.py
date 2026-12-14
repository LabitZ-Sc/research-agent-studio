"""Build reviewable source and self-contained Windows x64 archives."""
import hashlib
import importlib.metadata as metadata
from pathlib import Path
import re
import runpy
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
VERSION = runpy.run_path(str(ROOT / "app" / "__init__.py"))["VERSION"]
BUILD = ROOT / ".build"
OUT = ROOT / "dist"
PYTHON_URL = "https://www.python.org/ftp/python/3.13.13/python-3.13.13-embed-amd64.zip"
SHA256 = "8766a8775746235e23cf5aee5027ab1060bb981d93110577adcf3508aa0cbd55"
FILES = (
    "00_请先阅读.txt", "01_Offline_Demo.cmd", "02_Research.cmd", "03_Run_Tests.cmd",
    "README.md", "requirements.txt", "requirements-dev.txt", "requirements-windows.lock",
    "start.ps1", "launch.py", "scripts/refresh_news.py", "scripts/build_release.py",
    "Dockerfile", "docker-compose.yml", ".dockerignore", ".gitignore",
    "Demo.html", "docs/guide.html", "docs/demo.gif", "docs/overview.png", "docs/evidence.png", "docs/openapi.json",
    "static/app.js", "static/core.js", "static/news.js", "static/workspace.js",
    "static/library.js", "static/style.css", "static/index.html",
)
PREFIX = "ResearchStudio/"


def source_files():
    paths = [ROOT / filename for filename in FILES]
    for pattern in ("app/*.py", "app/api/*.py", "tests/conftest.py", "tests/test_*.py"):
        paths.extend(sorted(ROOT.glob(pattern)))
    for p in paths:
        if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(ROOT):
            raise ValueError(str(p))
        data = p.read_bytes()
        if p.suffix in (".cmd", ".txt"):
            data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        if p.name.startswith("00_"):
            data = data.decode("utf-8-sig").encode("utf-8-sig")
        yield p.relative_to(ROOT).as_posix(), data


def portable_files():
    runtime = BUILD / "python.zip"
    if not runtime.exists():
        with urlopen(PYTHON_URL, timeout=60) as response:
            runtime.write_bytes(response.read())
    if hashlib.sha256(runtime.read_bytes()).hexdigest() != SHA256:
        raise ValueError("Python runtime checksum mismatch")
    with ZipFile(runtime) as z:
        for name in z.namelist():
            data = z.read(name)
            if name == "python313._pth":
                data = b"python313.zip\r\n.\r\n..\\site\r\n..\\\r\n"
            yield "runtime/" + name, data
    site = BUILD / "site"
    installed = list(metadata.distributions(path=[str(site)]))
    expected = set((ROOT / "requirements-windows.lock").read_text().splitlines())
    if {f"{p.name}=={p.version}" for p in installed} != expected:
        raise ValueError("Use a clean .build/site with requirements-windows.lock")
    for dist in installed:
        for file in dist.files or []:
            p = Path(dist.locate_file(file)).resolve()
            if not p.is_relative_to(site) or not p.is_file():
                continue
            relative = p.relative_to(site)
            if relative.parts[0] == "bin" or "__pycache__" in relative.parts or p.suffix == ".pyc":
                continue
            yield "site/" + relative.as_posix(), p.read_bytes()


def build(portable):
    kind = "Windows-x64" if portable else "Source"
    target = OUT / f"ResearchStudio-{VERSION}-{kind}.zip"
    temp = target.with_suffix(".tmp")
    names=set()
    with ZipFile(temp, "w", compression=ZIP_DEFLATED, compresslevel=6) as package:
        def add(name, data):
            if name in names or ".." in Path(name).parts or name.startswith("/") or re.search(
                r"(^|/)(data|\.git|__pycache__)/|\.(dpapi|db|sqlite|log|pyc)$|(^|/)\.env$", name
            ):
                raise ValueError(name)
            names.add(name)
            package.writestr(PREFIX+name, data)
        for name,data in source_files():
            add(name,data)
        if portable:
            for name,data in portable_files():
                add(name,data)
    with ZipFile(temp) as z:
        if z.testzip() is not None:
            raise ValueError("Archive integrity check failed")
    temp.replace(target)
    print(target.name,len(names),target.stat().st_size)
    return hashlib.sha256(target.read_bytes()).hexdigest()+"  "+target.name


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    BUILD.mkdir(exist_ok=True)
    checksums = [build(portable) for portable in (False, True)]
    demo = OUT / f"ResearchStudio-{VERSION}-Demo.html"
    demo.write_bytes((ROOT / "Demo.html").read_bytes())
    checksums.append(hashlib.sha256(demo.read_bytes()).hexdigest() + "  " + demo.name)
    (OUT/"SHA256SUMS.txt").write_text("\n".join(checksums)+"\n", encoding="ascii")
