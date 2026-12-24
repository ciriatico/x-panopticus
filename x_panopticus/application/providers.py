"""The language models a person can use, and their keys. The same for every environment."""
from ..domain.errors import DomainError, NotFound
from .ports import KeyStore, Labeller


class Providers:
    def __init__(self, keys: KeyStore, known: dict[str, Labeller]):
        self.keys, self.known = keys, known

    def get(self, name: str) -> Labeller:
        if name not in self.known:
            raise NotFound("provider_not_found", name)
        return self.known[name]

    def overview(self) -> list[dict]:
        """Which providers can be used. Keys are write-only: only whether there is one."""
        return [{"id": name, "local": x.local, "ready": x.local or self.keys.has(name), "suggested": x.suggested,
                 "url": self.keys.url(name) if x.local else None} for name, x in self.known.items()]

    async def models(self, name: str) -> list[dict]:
        """Also the connection test: it costs nothing and fails when the key or address is wrong."""
        provider = self.get(name)
        return [{"id": x, "price": provider.price(x)} for x in await provider.models()]

    def set_key(self, name: str, key: str):
        if self.get(name).local or not (key := key.strip()) or not key.isascii() or any(x.isspace() for x in key):
            raise DomainError("bad_key")
        self.keys.set(name, key)

    def set_url(self, name: str, url: str):
        url = url.strip().rstrip("/")
        if not self.get(name).local or not url.startswith(("http://", "https://")):
            raise DomainError("bad_url")
        self.keys.set_url(name, url)

    def forget_key(self, name: str):
        self.keys.delete(name)
