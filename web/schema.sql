PRAGMA foreign_keys = OFF;

DROP VIEW IF EXISTS game_info;
DROP TABLE IF EXISTS unlocks;
DROP TABLE IF EXISTS owns;
DROP TABLE IF EXISTS wishlist;
DROP TABLE IF EXISTS friend;
DROP TABLE IF EXISTS available_on;
DROP TABLE IF EXISTS reviews;
DROP TABLE IF EXISTS works_on;
DROP TABLE IF EXISTS employment;
DROP TABLE IF EXISTS develops;
DROP TABLE IF EXISTS acquires;
DROP TABLE IF EXISTS achievement;
DROP TABLE IF EXISTS game_genre;
DROP TABLE IF EXISTS game;
DROP TABLE IF EXISTS player;
DROP TABLE IF EXISTS platform;
DROP TABLE IF EXISTS media;
DROP TABLE IF EXISTS developer;
DROP TABLE IF EXISTS company;

PRAGMA foreign_keys = ON;

CREATE TABLE player (
    player_id   INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    email       TEXT,
    join_date   DATE
);

CREATE TABLE company (
    company_id    INTEGER PRIMARY KEY,
    name          TEXT NOT NULL UNIQUE,
    founded_year  INTEGER,
    owner         TEXT,
    is_active     BOOLEAN
);

CREATE TABLE game (
    game_id       INTEGER PRIMARY KEY,
    title         TEXT NOT NULL,
    release_year  INTEGER,
    age_rating    INTEGER,
    publisher_id  INTEGER NOT NULL REFERENCES company(company_id)
);

CREATE TABLE game_genre (
    game_id  INTEGER REFERENCES game(game_id),
    genre    TEXT,
    PRIMARY KEY (game_id, genre)
);

CREATE TABLE platform (
    name  TEXT PRIMARY KEY,
    type  TEXT CHECK (type IN ('pc', 'phone', 'console'))
);

CREATE TABLE media (
    name        TEXT PRIMARY KEY,
    media_type  TEXT,
    owner       TEXT
);

CREATE TABLE developer (
    dev_id  INTEGER PRIMARY KEY,
    name    TEXT
);

CREATE TABLE achievement (
    game_id      INTEGER REFERENCES game(game_id) ON DELETE CASCADE,
    ach_name     TEXT,
    description  TEXT,
    PRIMARY KEY (game_id, ach_name)
);

CREATE TABLE friend (
    user_id    INTEGER REFERENCES player(player_id),
    friend_id  INTEGER REFERENCES player(player_id),
    since      DATE,
    PRIMARY KEY (user_id, friend_id),
    CHECK (user_id <> friend_id)
);

CREATE TABLE wishlist (
    player_id   INTEGER REFERENCES player(player_id),
    game_id     INTEGER REFERENCES game(game_id),
    added_date  DATE,
    PRIMARY KEY (player_id, game_id)
);

CREATE TABLE owns (
    player_id      INTEGER REFERENCES player(player_id),
    game_id        INTEGER REFERENCES game(game_id),
    purchase_date  DATE,
    price_paid     NUMERIC(8, 2),
    play_hours     NUMERIC(8, 1) NOT NULL DEFAULT 0 CHECK (play_hours >= 0),
    status         TEXT NOT NULL DEFAULT 'not_started'
                   CHECK (status IN ('not_started', 'playing', 'completed', 'dropped')),
    my_rating      INTEGER CHECK (my_rating BETWEEN 1 AND 10),
    PRIMARY KEY (player_id, game_id)
);

CREATE TABLE unlocks (
    player_id    INTEGER REFERENCES player(player_id),
    game_id      INTEGER,
    ach_name     TEXT,
    unlock_date  DATE,
    PRIMARY KEY (player_id, game_id, ach_name),
    FOREIGN KEY (game_id, ach_name) REFERENCES achievement(game_id, ach_name)
);

CREATE TABLE available_on (
    game_id        INTEGER REFERENCES game(game_id),
    platform_name  TEXT REFERENCES platform(name),
    price          NUMERIC(8, 2),
    min_ram        NUMERIC(6, 2),
    min_gpu        TEXT,
    disk_space     NUMERIC(8, 2),
    PRIMARY KEY (game_id, platform_name)
);

CREATE TABLE reviews (
    game_id      INTEGER REFERENCES game(game_id),
    media_name   TEXT REFERENCES media(name),
    score        NUMERIC(5, 1),
    review_date  DATE,
    url          TEXT,
    PRIMARY KEY (game_id, media_name)
);

CREATE TABLE works_on (
    dev_id   INTEGER REFERENCES developer(dev_id),
    game_id  INTEGER REFERENCES game(game_id),
    role     TEXT,
    PRIMARY KEY (dev_id, game_id)
);

CREATE TABLE employment (
    dev_id      INTEGER REFERENCES developer(dev_id),
    company_id  INTEGER REFERENCES company(company_id),
    start_date  DATE,
    end_date    DATE,
    PRIMARY KEY (dev_id, company_id, start_date),
    CHECK (end_date >= start_date)
);

CREATE TABLE develops (
    game_id     INTEGER REFERENCES game(game_id),
    company_id  INTEGER REFERENCES company(company_id),
    PRIMARY KEY (game_id, company_id)
);

CREATE TABLE acquires (
    subsidiary_id  INTEGER PRIMARY KEY REFERENCES company(company_id),
    parent_id      INTEGER NOT NULL REFERENCES company(company_id),
    acquire_date   DATE,
    CHECK (parent_id <> subsidiary_id)
);

CREATE VIEW game_info AS
SELECT g.game_id, g.title, g.release_year, g.age_rating, c.name AS publisher, g.publisher_id,
       (SELECT group_concat(genre, ', ' ORDER BY genre) FROM game_genre gg
         WHERE gg.game_id = g.game_id) AS genres,
       (SELECT group_concat(platform_name, ', ' ORDER BY platform_name) FROM available_on a
         WHERE a.game_id = g.game_id) AS platforms,
       (SELECT MIN(price) FROM available_on a WHERE a.game_id = g.game_id) AS price,
       (SELECT AVG(my_rating) FROM owns o WHERE o.game_id = g.game_id) AS avg_rating,
       (SELECT COUNT(my_rating) FROM owns o WHERE o.game_id = g.game_id) AS num_ratings
FROM game g
JOIN company c ON c.company_id = g.publisher_id;

CREATE TRIGGER unlocks_owned
    BEFORE INSERT ON unlocks
    WHEN NOT EXISTS (SELECT 1 FROM owns WHERE player_id = NEW.player_id AND game_id = NEW.game_id)
BEGIN
    SELECT RAISE(ABORT, 'player does not own game');
END;
