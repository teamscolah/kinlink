from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from kinlink.sources.base import SourceData, SourceError, as_text


@dataclass(frozen=True)
class MongoSource:
    uri: str
    database: str
    collection: str
    filter: dict[str, Any] = field(default_factory=dict)

    def read(self, columns: list[str]) -> SourceData:
        projection = {column: 1 for column in columns}
        try:
            with MongoClient(self.uri, serverSelectionTimeoutMS=10_000) as client:
                documents = client[self.database][self.collection].find(self.filter, projection)
                rows = [[as_text(_lookup(doc, column)) for column in columns] for doc in documents]
        except PyMongoError as error:
            raise SourceError(f"MongoDB: {error}") from error
        return SourceData(pd.DataFrame(rows, columns=columns, dtype=object))


def _lookup(document: dict[str, Any], path: str) -> Any:
    value: Any = document
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value
