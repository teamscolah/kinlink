from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import unquote, urlparse

import pandas as pd
import pymysql

from kinlink.sources.base import SourceData, SourceError, as_text, select_columns


@dataclass(frozen=True)
class MySqlSource:
    url: str
    table: str | None
    query: str | None

    def read(self, columns: list[str]) -> SourceData:
        sql = self.query or (
            f"SELECT {', '.join(_quote(c) for c in columns)} FROM {_quote(str(self.table))}"
        )
        try:
            with _connect(self.url) as connection, connection.cursor() as cursor:
                cursor.execute(sql)
                names = [description[0] for description in cursor.description]
                rows = [[as_text(value) for value in row] for row in cursor.fetchall()]
        except pymysql.MySQLError as error:
            raise SourceError(f"MySQL: {error}") from error
        frame = pd.DataFrame(rows, columns=names, dtype=object)
        return SourceData(select_columns(frame, columns, "the MySQL result"))


def _connect(url: str) -> pymysql.Connection:
    parsed = urlparse(url)
    if parsed.scheme != "mysql" or not parsed.path.strip("/"):
        raise SourceError("MySQL url must look like mysql://user:password@host:3306/database")
    return pymysql.connect(
        host=parsed.hostname or "localhost",
        port=parsed.port or 3306,
        user=unquote(parsed.username or ""),
        password=unquote(parsed.password or ""),
        database=parsed.path.strip("/"),
        charset="utf8mb4",
        read_timeout=600,
    )


def _quote(identifier: str) -> str:
    return "`" + identifier.replace("`", "``") + "`"
