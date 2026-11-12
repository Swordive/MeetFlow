from typing import Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


class Message(BaseModel):
    message: str


def make_page(schema: type[BaseModel], items, total: int, page: int, page_size: int) -> "Page":
    """Build a typed Page from ORM objects (explicit validation, no reliance on response coercion)."""
    return Page[schema](  # type: ignore[valid-type]
        items=[schema.model_validate(i) for i in items], total=total, page=page, page_size=page_size
    )
