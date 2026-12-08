import csv
import sqlite3
from pathlib import Path

HERE = Path(__file__).parent
DATA = HERE.parent / 'data'
DB_PATH = HERE / 'gamedb.sqlite3'

TABLES = ['player', 'company', 'game', 'game_genre', 'platform', 'media', 'developer',
          'achievement', 'friend', 'wishlist', 'owns', 'unlocks', 'available_on', 'reviews',
          'works_on', 'employment', 'develops', 'acquires']

conn = sqlite3.connect(DB_PATH)
conn.executescript((HERE / 'schema.sql').read_text(encoding='utf-8'))
with conn:
    for table in TABLES:
        with open(DATA / f'{table}.csv', encoding='utf-8', newline='') as f:
            reader = csv.reader(f)
            header = next(reader)
            sql = f"INSERT INTO {table} ({', '.join(header)}) VALUES ({', '.join('?' * len(header))})"
            # Empty fields mean NULL.
            conn.executemany(sql, ([v if v != '' else None for v in row] for row in reader))
        count = conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
        print(f'{table:14} {count:6} rows')
conn.close()
