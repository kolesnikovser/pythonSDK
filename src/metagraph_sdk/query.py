"""Small FLWOR subset, translated to the documented structured endpoint."""

import json
import re

from .models import Filter, Query

_PATTERN = re.compile(
    r"for\s+\$(?P<var>\w+)\s+in\s+/(?P<type>\w+)"
    r'(?:\s+where\s+\$(?P=var)/(?P<field>\w+)\s*=\s*(?P<value>"(?:[^"\\]|\\.)*"|-?\d+|true|false))?'
    r"\s+return\s+\$(?P=var)(?:/(?P<column>\w+))?"
)


def parse_query(text: str) -> Query:
    match = _PATTERN.fullmatch(text.strip())
    if not match:
        raise ValueError('Expected: for $t in /Task where $t/status = "Active" return $t/title')
    data = match.groupdict()
    filters = []
    if data["field"]:
        filters.append(Filter(field=data["field"], operator="eq", value=json.loads(data["value"])))
    return Query(
        element_type=data["type"],
        filters=filters,
        select_fields=[data["column"]] if data["column"] else [],
    )
