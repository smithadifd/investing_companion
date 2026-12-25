"""Refuse a NUL character in the query of a request, for every route at once.

No stored text holds U+0000, so no filter can match one. The query is checked
here, once and before the route runs, instead of in each filter.

The check is the validation of a query model, not a dependency that raises.
FastAPI collects validation errors while it goes on resolving the route's other
dependencies, so a caller without a login still gets the 401 of that route.
"""

from typing import Annotated, Any

from fastapi import Query, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, model_validator
from pydantic_core import PydanticCustomError

NUL = "\x00"
NUL_IN_QUERY = "nul_in_query"
NUL_IN_QUERY_MESSAGE = "The query must not contain a NUL character"


class _QueryText(BaseModel):
    """Every parameter of the query, decoded, whether the route knows it or not."""

    @model_validator(mode="before")
    @classmethod
    def _refuse_nul(cls, data: dict[str, Any]) -> dict[str, Any]:
        for name, value in data.items():
            # A parameter that is sent more than once arrives as a list.
            values = value if isinstance(value, list) else [value]
            if any(NUL in text for text in (name, *values)):
                raise PydanticCustomError(NUL_IN_QUERY, NUL_IN_QUERY_MESSAGE)
        return data


def refuse_nul_in_query(
    _query: Annotated[_QueryText, Query(include_in_schema=False)],
) -> None:
    """App-wide dependency: a NUL in a query name or value is a 422."""


async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """The usual 422, except that a refused NUL is answered without the input."""
    if any(error["type"] == NUL_IN_QUERY for error in exc.errors()):
        exc = RequestValidationError(
            [{"type": NUL_IN_QUERY, "loc": ("query",), "msg": NUL_IN_QUERY_MESSAGE}]
        )
    return await request_validation_exception_handler(request, exc)
