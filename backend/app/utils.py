from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import inspect


def _convert(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="ignore")
    return value


def serialize(obj, exclude: set[str] | None = None) -> dict:
    """把 ORM 对象转成可 JSON 序列化的 dict。"""
    if obj is None:
        return {}
    exclude = exclude or set()
    result: dict[str, Any] = {}
    for column in inspect(obj).mapper.column_attrs:
        key = column.key
        if key in exclude:
            continue
        result[key] = _convert(getattr(obj, key))
    return result


def serialize_list(objs, exclude: set[str] | None = None) -> list[dict]:
    return [serialize(o, exclude) for o in objs]


def money(value: float) -> float:
    return round(float(value or 0), 4)
