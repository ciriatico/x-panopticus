"""Groups of accounts, named and coloured by a person. An algorithm may suggest who goes where."""
import re
from dataclasses import dataclass

from .errors import DomainError


@dataclass(frozen=True)
class Grouping:
    """Belongs to accounts, not to one drawing, so the same groups colour every network."""
    name: str
    groups: tuple[dict, ...]          # {"id", "name", "colour"}
    members: dict[str, dict]          # account, lower case -> {"group", "sure"}; sure = a person decided
    origin: str = ""                  # how the suggestion was made, for the record

    @classmethod
    def of(cls, values: dict) -> "Grouping":
        name = str(values.get("name") or "").strip()[:200]
        if not name:
            raise DomainError("grouping_name")
        groups = tuple({"id": int(x["id"]), "name": str(x.get("name") or "").strip()[:80], "colour": str(x.get("colour"))} for x in values.get("groups") or [])
        ids = {x["id"] for x in groups}
        if len(ids) < len(groups) or len(groups) > 40 or not all(re.fullmatch(r"#[0-9a-fA-F]{6}", x["colour"]) for x in groups):
            raise DomainError("bad_grouping")
        members = {str(k).lower(): {"group": int(v["group"]), "sure": bool(v.get("sure"))} for k, v in (values.get("members") or {}).items()}
        # Whoever was in a removed group is simply without one.
        return cls(name, groups, {k: v for k, v in members.items() if v["group"] in ids}, str(values.get("origin") or "")[:500])

    def data(self) -> dict:
        return {"name": self.name, "groups": list(self.groups), "members": self.members, "origin": self.origin}

    def find(self, account: str) -> tuple[dict, bool] | None:
        """(group, whether a person decided) for an account."""
        member = self.members.get(account.lower())
        return member and (next(x for x in self.groups if x["id"] == member["group"]), member["sure"])
