"""API keys and addresses, in a file only this user can read."""
import json
import os
from pathlib import Path


class FileKeyStore:
    def __init__(self, path: Path):
        self.path = path

    def _read(self) -> dict:
        text = self.path.read_text() if self.path.exists() else ""
        return {"keys": {}, "urls": {}, **(json.loads(text) if text else {})}

    def _write(self, data: dict):
        fresh = self.path.with_suffix(".new")
        fresh.touch(mode=0o600)
        fresh.chmod(0o600)
        fresh.write_text(json.dumps(data))
        fresh.replace(self.path)

    def has(self, provider: str) -> bool:
        return provider in self._read()["keys"]

    def get(self, provider: str) -> str:
        return self._read()["keys"].get(provider, "")

    def set(self, provider: str, key: str):
        data = self._read()
        data["keys"][provider] = key
        self._write(data)

    def delete(self, provider: str):
        data = self._read()
        data["keys"].pop(provider, None)
        self._write(data)

    def url(self, provider: str) -> str:
        return self._read()["urls"].get(provider) or os.environ.get(f"PANOPTICUS_{provider.upper()}_URL", "http://localhost:11434")

    def set_url(self, provider: str, url: str):
        data = self._read()
        data["urls"][provider] = url
        self._write(data)
