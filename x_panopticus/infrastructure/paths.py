"""Where things live on disk."""
import os
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]


def data_file() -> Path:
    """Collected data. Inside the project by default, and ignored by git."""
    folder = Path(os.environ.get("PANOPTICUS_DATA", PROJECT / "data")).expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "panopticus.db"


def shown_data_file() -> str:
    """The same file as the person finds it. Inside a container the real path would mean nothing to them."""
    return os.environ.get("PANOPTICUS_DATA_SHOWN") or str(data_file())


def credentials_file(name: str = "session.db") -> Path:
    """Session cookies and API keys. Kept apart from the data, so sharing the data never shares them."""
    default = Path.home() / ".local/share/x-panopticus"
    folder = Path(os.environ.get("PANOPTICUS_CREDENTIALS", default)).expanduser()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / name
    if not path.exists():
        path.touch(mode=0o600)
    path.chmod(0o600)
    return path
