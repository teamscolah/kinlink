import shutil

import pymysql
import pytest
from pymongo import MongoClient

from kinlink.sources.mongo_source import MongoSource
from kinlink.sources.mysql_source import MySqlSource

pytestmark = [
    pytest.mark.containers,
    pytest.mark.skipif(shutil.which("docker") is None, reason="needs Docker"),
]
MySqlContainer = pytest.importorskip("testcontainers.mysql").MySqlContainer
MongoDbContainer = pytest.importorskip("testcontainers.mongodb").MongoDbContainer


def test_mysql_reads_only_the_requested_columns() -> None:
    with MySqlContainer("mysql:8.4") as mysql:
        host, port = mysql.get_container_host_ip(), int(mysql.get_exposed_port(3306))
        url = f"mysql://{mysql.username}:{mysql.password}@{host}:{port}/{mysql.dbname}"
        connection = pymysql.connect(
            host=host,
            port=port,
            user=mysql.username,
            password=mysql.password,
            database=mysql.dbname,
        )
        with connection, connection.cursor() as cursor:
            cursor.execute("CREATE TABLE people (id INT, name VARCHAR(50), secret VARCHAR(10))")
            cursor.execute("INSERT INTO people VALUES (1, 'Ama Mensah', 'x'), (2, NULL, 'y')")
            connection.commit()
        data = MySqlSource(url, "people", None).read(["id", "name"])
    assert data.records.to_dict("records") == [
        {"id": "1", "name": "Ama Mensah"},
        {"id": "2", "name": None},
    ]


def test_mongodb_flattens_nested_fields_and_applies_the_filter() -> None:
    with MongoDbContainer("mongo:7") as mongo:
        uri = mongo.get_connection_url()
        with MongoClient(uri) as client:
            client.registry.people.insert_many(
                [
                    {"_id": "a", "name": {"first": "Ama", "last": "Mensah"}, "status": "ACTIVE"},
                    {"_id": "b", "name": {"first": "Yaw"}, "status": "CLOSED"},
                ]
            )
        data = MongoSource(uri, "registry", "people", {"status": "ACTIVE"}).read(
            ["_id", "name.first", "name.last"]
        )
    assert data.records.to_dict("records") == [
        {"_id": "a", "name.first": "Ama", "name.last": "Mensah"}
    ]
