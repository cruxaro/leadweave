import json
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from .model import Network, Scenario, canonical, sha
from .planner import solve

SCHEMA = """
CREATE TABLE networks(
 id TEXT PRIMARY KEY,name TEXT NOT NULL,body TEXT NOT NULL,created TEXT NOT NULL
) STRICT;
CREATE TABLE runs(
 id TEXT PRIMARY KEY,network TEXT NOT NULL REFERENCES networks(id),name TEXT NOT NULL,
 scenario TEXT NOT NULL,result TEXT NOT NULL,status TEXT NOT NULL,
 created TEXT NOT NULL
) STRICT;
CREATE INDEX run_network ON runs(network,created DESC);
"""


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path):
        self.path = path.resolve()

    @contextmanager
    def connect(self, *, write=False):
        if not self.path.is_file():
            raise ValueError("initialize the workspace before opening it")
        with closing(sqlite3.connect(self.path, timeout=4, isolation_level=None)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA synchronous=FULL")
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    def init(self):
        os.close(os.open(self.path, os.O_WRONLY | os.O_CREAT, 0o600))
        with self.connect(write=True) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise ValueError("workspace was created by an unsupported schema version")
            if version == 0:
                for statement in SCHEMA.split(";"):
                    if statement.strip():
                        conn.execute(statement)
                conn.execute("PRAGMA user_version=1")
        with closing(sqlite3.connect(self.path, timeout=4)) as conn:
            if conn.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                raise ValueError("workspace must be on a WAL-capable local filesystem")

    def import_network(self, network):
        body = network.model_dump(mode="json")
        key = sha(body)
        with self.connect(write=True) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO networks VALUES(?,?,?,?)",
                (key, network.name, canonical(body), now()),
            )
        return key

    def network(self, key):
        with self.connect() as conn:
            item = conn.execute("SELECT body FROM networks WHERE id=?", (key,)).fetchone()
        if item is None:
            raise KeyError("network snapshot was not found")
        return Network.model_validate_json(item["body"])

    def create(self, key, scenario):
        network = self.network(key)
        result = solve(network, scenario)
        encoded = scenario.model_dump(mode="json")
        identifier = result["inputs_hash"]
        if result["status"] in ("optimal", "infeasible"):
            with self.connect(write=True) as conn:
                conn.execute(
                    "INSERT OR IGNORE INTO runs VALUES(?,?,?,?,?,?,?)",
                    (
                        identifier,
                        key,
                        scenario.name,
                        canonical(encoded),
                        canonical(result),
                        result["status"],
                        now(),
                    ),
                )
        return identifier, result

    def run(self, key):
        with self.connect() as conn:
            item = conn.execute("SELECT * FROM runs WHERE id=?", (key,)).fetchone()
        if item is None:
            raise KeyError("recorded scenario was not found")
        return dict(item) | {
            "scenario": Scenario.model_validate_json(item["scenario"]),
            "result": json.loads(item["result"]),
        }

    def recent(self, key=None):
        with self.connect() as conn:
            models = conn.execute(
                "SELECT id,name,created FROM networks ORDER BY created DESC,id LIMIT 80"
            ).fetchall()
            runs = conn.execute(
                """SELECT r.id,r.name,r.status,r.network,r.created,n.name AS network_name
                FROM runs r JOIN networks n ON r.network=n.id WHERE (? IS NULL OR r.network=?)
                ORDER BY r.created DESC,r.rowid DESC LIMIT 80""",
                (key, key),
            ).fetchall()
        return models, runs

    def put_training(self, network):
        key = self.import_network(network)
        for name, known, alternates in (
            ("Before the alert", network.start, False),
            ("Outage", network.events[0].observed, False),
            ("Alternate sourcing", network.events[0].observed, True),
        ):
            self.create(key, Scenario(name=name, known_on=known, allow_alternates=alternates))
        return key
