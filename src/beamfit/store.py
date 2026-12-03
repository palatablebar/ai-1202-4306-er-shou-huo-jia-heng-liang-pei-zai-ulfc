from contextlib import contextmanager
from pathlib import Path
import sqlite3


SCHEMA = SCHEMA_VERSION = 1
SCHEMA_PATH = Path(__file__).with_name('schema.sql')


def initialize(connection):
    connection.execute('PRAGMA journal_mode=WAL').fetchone()
    existing = connection.execute('PRAGMA user_version').fetchone()[0]
    if existing > SCHEMA_VERSION:
        raise RuntimeError(f'Unsupported catalog schema {existing}; expected {SCHEMA_VERSION}')
    if existing < SCHEMA_VERSION:
        connection.executescript(SCHEMA_PATH.read_text(encoding='utf-8'))



from contextlib import closing


class Store:
    def __init__(self, filename):
        self.file = Path(filename)
        self.file.parent.mkdir(exist_ok=True,parents=True)
        with self.connection() as workspace:
            initialize(workspace)

    def open_handle(self):
        connection = sqlite3.connect(self.file,timeout=8.0,isolation_level=None)
        connection.row_factory = sqlite3.Row
        return connection

    @contextmanager
    def connection(self):
        with closing(self.open_handle()) as workspace:
            workspace.execute('PRAGMA foreign_keys=ON')
            yield workspace

    @contextmanager
    def transaction(self, *, write=False):
        with self.connection() as workspace:
            level = 'IMMEDIATE' if write else 'DEFERRED'
            workspace.execute('BEGIN '+level)
            try:
                yield workspace
            except BaseException:
                workspace.execute('ROLLBACK')
                raise
            else:
                workspace.execute('COMMIT')

    def healthy(self):
        with self.connection() as query:
            health = query.execute('SELECT (SELECT active FROM serving_head) AS edition').fetchone()
            backend = query.execute('PRAGMA journal_mode').fetchone()[0]
        return dict(health)|{'ready':True,'storage':backend}
