"""Build the Windows x64 executable using Go 1.26+ and official embeddable CPython."""
import argparse
import hashlib
import os
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON_URL = "https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-amd64.zip"
PYTHON_SHA256 = "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"
TOR_URL = "https://dist.torproject.org/torbrowser/16.0.3/tor-expert-bundle-windows-x86_64-16.0.3.tar.gz"
TOR_SHA256 = "b70cabe2b93b5b1fd144466e42afaabe7a1a470228912657b3b5776e9cb7a9f1"
TOR_FILES = ("tor/tor.exe", "docs/tor.txt", "docs/libevent.txt", "docs/openssl.txt", "docs/zlib.txt")
ASSETS = ("VERSION", "onion.py", "peerport.py", "router.py", "incoming.py", "network.py", "preferences.py", "reverse.py", "peer_download.py", "groups.py",
          "web/index.html", "web/style.css", "web/app.js", "web/peer.js", "web/reverse.js", "web/groups.js", "web/friends.js", "web/one_time.js", "web/icon.png")


def build(go, python_zip, tor_bundle, output):
    version = (ROOT / "VERSION").read_text().strip()
    goroot = Path(subprocess.check_output((go, "env", "GOROOT"), text=True).strip())
    with tempfile.TemporaryDirectory(prefix="build-peerport-") as tmp:
        temp = Path(tmp)
        if python_zip is None:
            python_zip = temp / "python.zip"
            with urllib.request.urlopen(PYTHON_URL, timeout=30) as source, python_zip.open("wb") as target:
                shutil.copyfileobj(source, target)
        with python_zip.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != PYTHON_SHA256:
                raise ValueError("The embeddable Python archive failed checksum verification.")
        if tor_bundle is None:
            tor_bundle = temp / "tor.tar.gz"
            with urllib.request.urlopen(TOR_URL, timeout=60) as source, tor_bundle.open("wb") as target:
                shutil.copyfileobj(source, target)
        with tor_bundle.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != TOR_SHA256:
                raise ValueError("The Tor expert bundle failed checksum verification.")
        for name in ("windows.go", "desktop_windows.go", "update_windows.go", "PeerPort.ico", "go.mod", "go.sum"):
            shutil.copyfile(ROOT / "packaging" / name, temp / name)
        subprocess.run(
            (go, "run", "github.com/tc-hib/go-winres@v0.3.3", "make", "--arch", "amd64",
             "--product-version", version, "--file-version", version,
             "--in", str(ROOT / "packaging/winres.json"), "--out", str(temp / "peerport")),
            cwd=temp, check=True,
        )
        env = dict(os.environ, CGO_ENABLED="0", GOOS="windows", GOARCH="amd64")
        subprocess.run((go, "mod", "download"), cwd=temp, env=env, check=True)
        libraries = {
            "github.com/wailsapp/wails/v2": "WAILS-LICENSE.txt",
            "github.com/wailsapp/go-webview2": "WEBVIEW2-LICENSE.txt",
        }
        with zipfile.ZipFile(python_zip) as runtime, zipfile.ZipFile(
            temp / "peerport-runtime.zip", "w", zipfile.ZIP_DEFLATED
        ) as bundle:
            for name in runtime.namelist():
                if name not in {"pythonw.exe", "python.cat"}:
                    bundle.writestr(name, runtime.read(name))
            with tarfile.open(tor_bundle, "r:gz") as tor:
                for name in TOR_FILES:
                    bundle.writestr(name, tor.extractfile(name).read())
            bundle.writestr("runtime-id", hashlib.sha256((PYTHON_SHA256 + TOR_SHA256).encode()).hexdigest()[:16])
            for name in ASSETS:
                bundle.write(ROOT / name, f"app/{name}")
            bundle.write(ROOT / "LICENSE", "PeerPort-LICENSE.txt")
            bundle.write(ROOT / "packaging/Tor-GPL-3.txt", "docs/GPL-3.txt")
            bundle.writestr("docs/tor-source.txt",
                            "Tor Expert Bundle 16.0.3, distributed unmodified.\n"
                            "Source and build configurations for this release:\n"
                            "https://gitlab.torproject.org/tpo/applications/tor-browser-build/-/tree/tbb-16.0.3-build1\n"
                            "https://gitlab.torproject.org/tpo/core/tor/-/tree/tor-0.4.9.17\n")
            bundle.write(goroot / "LICENSE", "GO-LICENSE.txt")
            for module, filename in libraries.items():
                directory = subprocess.check_output((go, "list", "-m", "-f", "{{.Dir}}", module), cwd=temp, env=env, text=True)
                bundle.write(Path(directory.strip()) / "LICENSE", filename)
            tray_notices = []
            tray_dependencies = [
                *("github.com/getlantern/" + module for module in
                  ("systray", "context", "errors", "golog", "hex", "hidden", "ops")),
                "github.com/go-stack/stack", "github.com/oxtoacart/bpool",
            ]
            for module in tray_dependencies:
                directory = subprocess.check_output((go, "list", "-m", "-f", "{{.Dir}}", module), cwd=temp, env=env, text=True)
                name = "LICENSE.md" if module == "github.com/go-stack/stack" else "LICENSE"
                notice = (Path(directory.strip()) / name).read_text(encoding="utf-8")
                tray_notices.append(f"--- {module} ---\n{notice}")
            bundle.writestr("SYSTRAY-LICENSE.txt", "\n\n".join(tray_notices))
        subprocess.run(
            (go, "build", "-trimpath", "-buildvcs=false", "-tags=desktop,production",
             f"-ldflags=-s -w -H windowsgui -X main.version={version}", "-o", str(output), "."),
            cwd=temp, env=env, check=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--go", default="go")
    parser.add_argument("--python-zip", type=Path)
    parser.add_argument("--tor-bundle", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "PeerPort.exe")
    args = parser.parse_args()
    build(args.go, args.python_zip, args.tor_bundle, args.output.resolve())


if __name__ == "__main__":
    main()
