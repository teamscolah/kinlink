import sys

import pytest

from kinlink.config import ConfigError, SourceSpec
from kinlink.sources import build_source


@pytest.mark.parametrize(
    ("source_type", "options", "driver", "module"),
    [
        (
            "mysql",
            {"url": "mysql://u:p@h/db", "table": "t"},
            "pymysql",
            "kinlink.sources.mysql_source",
        ),
        (
            "mongodb",
            {"uri": "mongodb://h", "database": "d", "collection": "c"},
            "pymongo",
            "kinlink.sources.mongo_source",
        ),
    ],
)
def test_missing_driver_names_the_extra_to_install(
    monkeypatch, tmp_path, source_type, options, driver, module
):
    monkeypatch.setitem(sys.modules, driver, None)
    monkeypatch.delitem(sys.modules, module, raising=False)
    with pytest.raises(ConfigError, match=rf"pip install 'kinlink\[{source_type}\]'"):
        build_source(SourceSpec(source_type, "id", options), uploads=None)
