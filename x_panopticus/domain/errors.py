"""Errors the application knows how to explain. `code` is translated by the UI."""


class DomainError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


class PlanError(DomainError):
    """The collection form has a problem."""


class NotFound(DomainError):
    pass


class Conflict(DomainError):
    """The action does not make sense in the current state."""


class CollectionStopped(DomainError):
    """A running collection must stop. `code` becomes the job's pause reason."""


class SessionUnavailable(CollectionStopped):
    """X no longer accepts the session, or it is temporarily rate limited."""
