"""Shared psycopg v3 row factories for Pydantic models."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, TypeVar

from psycopg.rows import BaseRowFactory, RowMaker, dict_row
from pydantic import BaseModel

_ModelT = TypeVar("_ModelT", bound=BaseModel)


def pydantic_row(model_cls: type[_ModelT]) -> BaseRowFactory[_ModelT]:
    """Build a psycopg row_factory that validates each row into a Pydantic model."""

    def factory(cursor: Any) -> RowMaker[_ModelT]:
        make_dict = dict_row(cursor)

        def make_row(values: Sequence[Any]) -> _ModelT:
            return model_cls.model_validate(make_dict(values))

        return make_row

    return factory
