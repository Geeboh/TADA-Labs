"""Interchangeable, isolated storage qualification adapters.

These adapters exercise an identical transactional claim/receipt contract on
disposable fixtures. They are NOT authorised to open the production ledger.
A backend is not operational simply because this small contract passes.
"""
from contextlib import contextmanager, closing
from pathlib import Path
import sqlite3
import re
from uuid import uuid4


def valid_count(count):
    if type(count) is not int or not 1<=count<=1_000_000:
        raise ValueError("Fixture count must be a positive bounded integer")


def valid_text(value):
    if not isinstance(value,str) or not value.strip() or "\0" in value or len(value)>1024:
        raise ValueError("Invalid fixture owner or receipt")


def valid_record(owner,task,receipt):
    valid_text(owner)
    valid_text(receipt)
    if type(task) is not int or not 0<=task<1_000_000:
        raise ValueError("Invalid fixture task ID")


class SQLiteFixture:
    name = "sqlite"

    def __init__(self, directory):
        self.path = Path(directory)/("backend-"+uuid4().hex+".db")
        if self.path.exists():
            raise FileExistsError(self.path)
        with self.transaction() as db:
            if db.execute("PRAGMA journal_mode=WAL").fetchone()[0]!="wal":
                raise ValueError("SQLite WAL must be enabled")
            db.execute("CREATE TABLE claims(id INTEGER PRIMARY KEY, owner TEXT, receipt TEXT)")

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path, timeout=15)) as db:
            db.execute("PRAGMA synchronous=FULL")
            with db:
                yield db

    def seed(self, count):
        valid_count(count)
        with self.transaction() as db:
            db.executemany("INSERT INTO claims(id) VALUES(?)", ((i,) for i in range(count)))

    def claim(self, owner, count):
        valid_text(owner)
        valid_count(count)
        with self.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            ids = [r[0] for r in db.execute(
                "SELECT id FROM claims WHERE owner IS NULL ORDER BY id LIMIT ?", (count,))]
            db.executemany("UPDATE claims SET owner=? WHERE id=?", ((owner,i) for i in ids))
            return ids

    def record(self, owner, task, receipt):
        valid_record(owner,task,receipt)
        with self.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT owner,receipt FROM claims WHERE id=?", (task,)).fetchone()
            if not row or row[0] != owner or row[1] not in (None,receipt):
                raise ValueError("Conflicting or unowned receipt")
            db.execute("UPDATE claims SET receipt=? WHERE id=?", (receipt,task))

    def rows(self):
        with self.transaction() as db:
            return list(db.execute("SELECT * FROM claims ORDER BY id"))

    def close(self):
        # The fixture belongs to the caller's temporary directory. No removal
        # of a database supplied by a caller is ever performed here.
        pass


class PostgreSQLFixture:
    name = "postgresql"

    def __init__(self, dsn):
        import psycopg
        self.driver = psycopg
        self.dsn = dsn
        self.schema = "athena_fixture_"+uuid4().hex
        assert re.fullmatch(r"athena_fixture_[0-9a-f]{32}",self.schema)
        self.table = self.schema+".claims"
        with self.transaction() as db:
            db.execute("CREATE SCHEMA "+self.schema)
            db.execute("CREATE TABLE "+self.table+"(id BIGINT PRIMARY KEY, owner TEXT, receipt TEXT)")

    @contextmanager
    def transaction(self):
        with self.driver.connect(self.dsn,connect_timeout=5) as db:
            db.execute("SET LOCAL synchronous_commit=on")
            if db.execute("SHOW fsync").fetchone()[0]!="on":
                raise ValueError("PostgreSQL fsync must be enabled")
            yield db

    def seed(self,count):
        valid_count(count)
        with self.transaction() as db:
            with db.cursor().copy("COPY "+self.table+"(id) FROM STDIN") as copy:
                for i in range(count):
                    copy.write_row((i,))

    def claim(self,owner,count):
        valid_text(owner)
        valid_count(count)
        with self.transaction() as db:
            return [r[0] for r in db.execute(
                "WITH picked AS (SELECT id FROM "+self.table+
                " WHERE owner IS NULL ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED) "
                "UPDATE "+self.table+" AS c SET owner=%s FROM picked WHERE c.id=picked.id RETURNING c.id",
                (count,owner))]

    def record(self,owner,task,receipt):
        valid_record(owner,task,receipt)
        with self.transaction() as db:
            row=db.execute("SELECT owner,receipt FROM "+self.table+" WHERE id=%s FOR UPDATE",(task,)).fetchone()
            if not row or row[0]!=owner or row[1] not in (None,receipt):
                raise ValueError("Conflicting or unowned receipt")
            db.execute("UPDATE "+self.table+" SET receipt=%s WHERE id=%s",(receipt,task))

    def rows(self):
        with self.transaction() as db:
            return list(db.execute("SELECT * FROM "+self.table+" ORDER BY id"))

    def close(self):
        with self.transaction() as db:
            db.execute("DROP SCHEMA "+self.schema+" CASCADE")


# Additional engines register here, implement the same methods and run the
# exact same contract. There is no fallback to a different engine on failure.
FIXTURES = {c.name:c for c in (SQLiteFixture,PostgreSQLFixture)}


@contextmanager
def fixture(name, location):
    factory=FIXTURES.get(name)
    if factory is None:
        raise ValueError("Unqualified fixture backend: "+name)
    backend=factory(location)
    try:
        yield backend
    finally:
        backend.close()
