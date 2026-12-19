"""D-分页：page/size（page 从 1 起，size 默认 20、上限 100），响应 {items, page, size, total}。"""

from __future__ import annotations

from typing import Generic, TypeVar

from fastapi import Query
from pydantic import BaseModel

T = TypeVar("T")


class PageParams:
    def __init__(self, page: int = 1, size: int = 20) -> None:
        self.page = page
        self.size = size

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.size


class Page(BaseModel, Generic[T]):
    items: list[T]
    page: int
    size: int
    total: int


def page_params(
    page: int = Query(1, ge=1, description="页码，从 1 起"),
    size: int = Query(20, ge=1, le=100, description="每页条数，上限 100"),
) -> PageParams:
    return PageParams(page=page, size=size)
