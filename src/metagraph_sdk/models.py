"""Public DTOs. Snake case in Python, camelCase on the wire."""

import json
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints, model_validator
from pydantic.alias_generators import to_camel

type Revision = Annotated[int, Field(ge=0, le=2**64 - 1, strict=True)]
type Identifier = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)
]
type GepId = (
    Annotated[int, Field(ge=0, le=2**64 - 1, strict=True)]
    | Annotated[str, Field(pattern=r"^(?:[A-Za-z]+#)?[0-9]+$")]
)
type MemoryKind = Literal["Working", "Episodic", "Semantic"]


class DTO(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")

    def wire(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True, exclude_none=True)


class Scope(DTO):
    model_config = ConfigDict(frozen=True, extra="forbid")
    agent_id: Identifier
    user_id: Identifier
    session_id: Identifier | None = None
    task_id: Identifier | None = None


class TypedLiteral(DTO):
    data_type: Literal[
        "bool",
        "int64",
        "decimal",
        "float64",
        "string",
        "bytes",
        "dateTime",
        "date",
        "time",
        "duration",
        "guid",
        "gepRef",
    ]
    value: JsonValue

    @model_validator(mode="after")
    def check_scalar(self):
        v = self.value
        if self.data_type == "int64" and (type(v) is not int or not -(2**63) <= v < 2**63):
            raise ValueError("int64 out of range")
        if self.data_type == "bool" and type(v) is not bool:
            raise ValueError("expected bool")
        if self.data_type == "string" and not isinstance(v, str):
            raise ValueError("expected string")
        return self


class Health(DTO):
    status: str
    engine: str
    head_revision: Revision


class RevisionInfo(DTO):
    revision: Revision
    committed_at_utc: datetime
    author: str = ""
    comment: str = ""


class Mutation(DTO):
    id: GepId
    revision: Revision


class LinkInput(DTO):
    kind: Identifier
    from_id: GepId
    to_id: GepId
    source_port: str | None = None
    target_port: str | None = None
    active: bool = True


class Link(LinkInput):
    revision: Revision


class CreateElement(DTO):
    type: Identifier
    attributes: dict[str, TypedLiteral] = {}
    children: list[GepId] = []
    author: str = "python-sdk"
    comment: str = ""


class UpdateElement(DTO):
    set_attributes: dict[str, TypedLiteral] = {}
    remove_attributes: list[str] = []
    add_children: list[GepId] = []
    remove_children: list[GepId] = []
    author: str = "python-sdk"
    comment: str = ""


class Element(Mutation):
    kind: Literal["Atom", "Literal", "Pair", "Key"]
    type: str
    attributes: dict[str, TypedLiteral] = {}
    children: list[GepId] = []
    links: list[Link] = []


class Subgraph(DTO):
    root_id: GepId
    revision: Revision
    elements: list[Element]
    links: list[Link] = []


class Filter(DTO):
    field: Identifier
    operator: Identifier
    value: JsonValue


class Query(DTO):
    element_type: str | None = None
    filters: list[Filter] = []
    traversals: list[dict[str, JsonValue]] = []
    select_fields: list[str] = []
    group_by_fields: list[str] = []
    aggregates: list[dict[str, JsonValue]] = []
    order_by: list[dict[str, JsonValue]] = []
    skip: int = Field(0, ge=0)
    take: int = Field(100, ge=1)
    revision: Revision | None = None


class QueryResult(DTO):
    rows: list[dict[str, JsonValue]]
    revision: Revision | None = None


class Pair(DTO):
    axis: Identifier
    value: TypedLiteral


class KeyInput(DTO):
    pairs: list[Pair] = Field(min_length=1)
    element_id: GepId | None = None


class Key(DTO):
    key_id: GepId
    element_ids: list[GepId] = []


class Slice(DTO):
    must_contain_pairs: list[Pair]


class SliceResult(DTO):
    keys: list[Key]


class MemoryPut(DTO):
    scope: Scope
    memory_kind: MemoryKind = "Semantic"
    key: Identifier
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    structured_fact: dict[str, TypedLiteral] = {}
    tags: list[str] = []
    source: Identifier
    author: Identifier
    expected_revision: Revision | None = None
    deleted: bool | None = None


class MemoryItem(MemoryPut):
    id: GepId
    revision: Revision
    created_at_utc: datetime
    updated_at_utc: datetime
    deleted: bool = False
    score: float | None = None

    @property
    def metadata(self) -> dict[str, JsonValue]:
        raw = self.structured_fact.get("_sdk_metadata")
        if raw is None:
            return {}
        if raw.data_type != "string" or not isinstance(raw.value, str):
            raise ValueError("Invalid metadata representation")
        value = json.loads(raw.value)
        if not isinstance(value, dict):
            raise TypeError("Expected a metadata object")
        return value


class MemorySearch(DTO):
    scope: Scope
    key: Identifier | None = None
    query: str | None = None
    tags: list[str] = []
    limit: int = Field(10, ge=1, le=1000)
    include_deleted: bool | None = None


class Event(DTO):
    event_id: str
    revision: Revision
    event_type: str
    subject_id: GepId | str
    timestamp_utc: datetime
    payload: dict[str, JsonValue] = {}


class History(DTO):
    events: list[Event]


class Operation(DTO):
    op: Literal["patch"] = "patch"
    id: GepId
    patch: UpdateElement


class ProposalInput(DTO):
    agent_id: Identifier
    base_revision: Revision
    reason: Identifier
    operations: list[Operation] = Field(min_length=1)


class Decision(DTO):
    approve: bool
    author: Identifier = "reviewer"


class Proposal(ProposalInput):
    proposal_id: str
    status: Literal["Pending", "Approved", "Rejected"]
    revision: Revision | None = None
