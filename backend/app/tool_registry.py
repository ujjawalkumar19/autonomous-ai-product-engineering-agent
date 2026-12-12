"""Backend-controlled registry for explicitly supported read-only operations."""
from dataclasses import dataclass
from typing import Callable
from pydantic import BaseModel, Field
from sqlalchemy import text
from .knowledge_api import search


class KnowledgeSearchInput(BaseModel):
    query: str = Field(min_length=2, max_length=200)


class KnowledgeSearchOutput(BaseModel):
    mode: str
    results: list[dict]


@dataclass(frozen=True)
class Tool:
    name: str
    purpose: str
    input_schema: type[BaseModel]
    output_schema: type[BaseModel]
    roles: frozenset[str]
    access: str
    timeout_seconds: int
    handler: Callable


def _knowledge_search(db, user, data: KnowledgeSearchInput):
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SET LOCAL statement_timeout = '5s'"))
    return search(db=db, user=user, q=data.query)


TOOLS = {"knowledge_search": Tool(name="knowledge_search", purpose="Search approved, authorised organisational knowledge", input_schema=KnowledgeSearchInput, output_schema=KnowledgeSearchOutput, roles=frozenset({"requester", "engineer", "product_manager", "admin"}), access="read", timeout_seconds=5, handler=_knowledge_search)}


def execute(name: str, args: dict, db, user):
    tool = TOOLS.get(name)
    if tool is None:
        raise ValueError("Unknown tool")
    if user.role not in tool.roles or tool.access != "read":
        raise PermissionError("Tool not authorised")
    validated = tool.input_schema.model_validate(args)
    return tool.output_schema.model_validate(tool.handler(db, user, validated)).model_dump()
