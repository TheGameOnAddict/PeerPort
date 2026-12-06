"""Small, local-only configuration for the sender's download address."""
import json
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile


def default_settings_file():
    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
        return root / "PeerPort" / "settings.json"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/PeerPort/settings.json"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "peerport/settings.json"


def load_settings(path, limit=8192, strict=False):
    if path is None:
        return {}
    try:
        with path.open(encoding="utf-8") as source:
            data = json.loads(source.read(limit))
        if isinstance(data, dict):
            return data
        if strict:
            raise ValueError("The saved configuration is not a JSON object.")
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        if strict:
            raise
    return {}


def save_settings(path, values):
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile("w", encoding="utf-8", prefix=".peerport-", dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            json.dump(values, output)
        temporary.replace(path)
    except OSError:
        if temporary:
            temporary.unlink(missing_ok=True)
        raise
