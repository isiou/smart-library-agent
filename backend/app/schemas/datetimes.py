"""Schema 时间字段类型"""

from datetime import datetime
from typing import Annotated

from pydantic import PlainSerializer

from app.utils.datetimes import as_local_iso


LocalDatetime = Annotated[
    datetime,
    PlainSerializer(as_local_iso, return_type=str, when_used="json"),
]
LocalDatetimeOptional = Annotated[
    datetime | None,
    PlainSerializer(as_local_iso, return_type=str, when_used="json"),
]
