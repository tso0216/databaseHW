from pathlib import Path

import psycopg

HERE = Path(__file__).parent
DATA = HERE.parent / 'data'

TABLES = ['player', 'company', 'game', 'game_genre', 'platform', 'media', 'developer',
          'achievement', 'friend', 'wishlist', 'owns', 'unlocks', 'available_on', 'reviews',
          'works_on', 'employment', 'develops', 'acquires']

with psycopg.connect('dbname=postgres', autocommit=True) as conn:
    if not conn.execute("SELECT 1 FROM pg_database WHERE datname = 'gamedb'").fetchone():
        conn.execute('CREATE DATABASE gamedb')

with psycopg.connect('dbname=gamedb') as conn:
    conn.execute((HERE / 'schema.sql').read_text(encoding='utf-8'))
    for table in TABLES:
        with open(DATA / f'{table}.csv', encoding='utf-8') as f:
            header = f.readline().strip()
            with conn.cursor().copy(f'COPY {table} ({header}) FROM STDIN WITH (FORMAT csv)') as copy:
                for line in f:
                    copy.write(line)
        count = conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
        print(f'{table:14} {count:6} rows')
