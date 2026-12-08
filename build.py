# build.py
# 讀取 raw/ 的真實資料，加上亂數產生的合成資料，輸出 18 張表到 data/*.csv
# 亂數種子固定為 42，所以每次執行結果都一樣。

import json
import os
import random
import re
from datetime import date, datetime, timedelta

import pandas as pd

random.seed(42)
TODAY = date(2026, 11, 30)


def load(filename):
    with open('raw/' + filename, encoding='utf-8') as f:
        return json.load(f)


def random_date(start, end=TODAY):
    if start >= end:
        return start
    return start + timedelta(days=random.randint(0, (end - start).days))


selected = load('selected.json')          # appid -> 遊戲資料
requirements = load('requirements.json')  # appid -> 各平台最低需求（HTML）
achievement_pages = load('achievements.json')  # appid -> [[名稱, 描述], ...]


# ============================================================
# company（Steam 的公司名稱 + Wikidata 的公司資料）
# ============================================================

def clean_name(name):
    # 讓 "Valve" 和 "Valve Corporation" 被當成同一家公司
    name = name.lower().replace(',', '').replace('.', '').strip()
    for suffix in [' inc', ' ltd', ' llc', ' corporation', ' corp', ' co', ' gmbh', ' limited', ' sa']:
        if name.endswith(suffix):
            name = name[:-len(suffix)].strip()
    return name


wikidata = {}
for row in load('wd_company.json'):
    wikidata[clean_name(row['cLabel'])] = row

companies = {}  # clean_name -> company row


def get_company_id(name):
    key = clean_name(name)
    if key not in companies:
        info = wikidata.get(key)
        row = {'company_id': len(companies) + 1, 'name': name,
               'founded_year': None, 'owner': None, 'is_active': None}
        if info:
            row['founded_year'] = info.get('founded')
            row['owner'] = info.get('owner')
            row['is_active'] = 0 if 'dissolved' in info else 1
        companies[key] = row
    return companies[key]['company_id']


# ============================================================
# acquires（Wikidata 的 parent organization）
# ============================================================

def is_wikidata_id(label):
    # Wikidata 沒有英文名稱時，label 會是 "Q12345" 這種 ID
    return label.startswith('Q') and label[1:].isdigit()


def start_date(row):
    # Wikidata 的日期未知時，start 會是一個網址，當成沒有日期
    start = row.get('start', '')
    return start[:10] if re.match(r'\d{4}-\d{2}-\d{2}', start) else None


# 一家公司有多個母公司時，取開始日期最新的那一個
parent_rows = sorted(load('wd_parent.json'), key=lambda r: r.get('start', ''))
parent_of = {}  # 子公司名稱 -> (母公司名稱, 日期)
for row in parent_rows:
    if is_wikidata_id(row['sLabel']) or is_wikidata_id(row['pLabel']):
        continue
    acquire_date = start_date(row)
    parent_of[row['sLabel']] = (row['pLabel'], acquire_date)

acquires = []
for sub, (parent, acquire_date) in parent_of.items():
    if sub == parent:
        continue
    # 互為母公司的資料不合理（例如公司改名），跳過
    if parent in parent_of and parent_of[parent][0] == sub:
        continue
    acquires.append({'subsidiary_id': get_company_id(sub),
                     'parent_id': get_company_id(parent),
                     'acquire_date': acquire_date})


# ============================================================
# game, game_genre, develops, available_on
# ============================================================

games = []
game_genre = []
develops = []
available_on = []
game_id_of = {}  # appid -> game_id


def get_size_gb(line):
    # "8 GB RAM" -> 8, "512 MB" -> 0.5
    match = re.search(r'([\d.]+)\s*(GB|MB|TB)', line, re.I)
    if not match:
        return None
    size = float(match.group(1))
    unit = match.group(2).upper()
    if unit == 'MB':
        size = size / 1024
    elif unit == 'TB':
        size = size * 1024
    return round(size, 2)


def parse_requirements(html):
    ram = gpu = disk = None
    # 每一行像 "<li><strong>Memory:</strong> 8 GB RAM<br></li>"
    text = html.replace('<br>', '\n').replace('</li>', '\n')
    text = re.sub(r'<[^>]+>', '', text)
    # 同一個欄位出現多次時（例如 "GPU Memory"），只取第一個
    for line in text.split('\n'):
        if ':' not in line:
            continue
        label, value = line.split(':', 1)
        label = label.lower()
        if 'memory' in label and ram is None:
            ram = get_size_gb(value)
        elif ('graphics' in label or 'video card' in label) and gpu is None:
            gpu = value.strip()[:100]
        elif ('storage' in label or 'hard' in label or 'disk' in label) and disk is None:
            disk = get_size_gb(value)
    return ram, gpu, disk


for appid, g in selected.items():
    year = int(g['release_date'][-4:])  # 例如 "Aug 21, 2012"
    if year > TODAY.year:
        continue
    game_id = len(games) + 1
    game_id_of[appid] = game_id
    games.append({'game_id': game_id, 'title': g['name'], 'release_year': year,
                  'age_rating': g['required_age'], 'publisher_id': get_company_id(g['publishers'][0])})

    for genre in g['genres']:
        game_genre.append({'game_id': game_id, 'genre': genre})

    for dev in g['developers']:
        develops.append({'game_id': game_id, 'company_id': get_company_id(dev)})

    for platform, req_key in [('windows', 'pc'), ('mac', 'mac'), ('linux', 'linux')]:
        if g[platform]:
            ram, gpu, disk = parse_requirements(requirements[appid][req_key])
            available_on.append({'game_id': game_id, 'platform_name': platform, 'price': g['price'],
                                 'min_ram': ram, 'min_gpu': gpu, 'disk_space': disk})

platforms = [
    {'name': 'windows', 'type': 'pc'}, {'name': 'mac', 'type': 'pc'}, {'name': 'linux', 'type': 'pc'},
]


# ============================================================
# media, reviews（Metacritic + Steam 商店頁上引用的媒體評分）
# ============================================================

# 同一家媒體在不同遊戲頁面上的拼法不同，統一成一種
MEDIA_ALIAS = {
    'PCGamer': 'PC Gamer', 'GiantBomb': 'Giant Bomb', 'Gamespot': 'GameSpot',
    'Games Radar': 'GamesRadar+', 'Games Radar+': 'GamesRadar+', 'GamesRadar': 'GamesRadar+', 'Gamesradar': 'GamesRadar+',
    'Gameinformer': 'Game Informer', 'GameInformer': 'Game Informer', 'GAME INFORMER': 'Game Informer',
    'The Sixth Axis': 'TheSixthAxis', 'PC INVASION': 'PC Invasion', 'PCInvasion': 'PC Invasion',
    'SCREEN RANT': 'Screen Rant', 'ScreenRant': 'Screen Rant', 'The Gamer': 'TheGamer',
    'Games TM': 'GamesTM', 'PC GamesN': 'PCGamesN', 'Gamestar': 'GameStar',
}

# 主要媒體的擁有者（手動查）
MEDIA_OWNER = {
    'Metacritic': 'Fandom', 'IGN': 'Ziff Davis', 'PC Gamer': 'Future plc', 'GameSpot': 'Fandom',
    'Eurogamer': 'IGN Entertainment', 'Destructoid': 'Gamurs', 'Polygon': 'Valnet', 'Game Informer': 'Gamer Media',
    'GamesRadar+': 'Future plc', 'Rock Paper Shotgun': 'IGN Entertainment', 'PCGamesN': 'Network N',
    'Push Square': 'Hookshot Media', 'Nintendo Life': 'Hookshot Media', 'VG247': 'Gamer Network',
}


def parse_press_quotes(text):
    # 格式：“Put a ring on it.” 10/10 – IGN “...” 5/5 – Games Radar
    results = []
    for part in text.replace('"', '“').split('“'):
        if '”' not in part:
            continue
        after_quote = part.split('”', 1)[1].strip()  # "10/10 – IGN"
        after_quote = after_quote.replace('—', '–').replace(' - ', ' – ')
        if '–' not in after_quote or '/' not in after_quote:
            continue
        score_text, media = after_quote.split('–', 1)
        media = media.split(',')[0].strip()
        try:
            score, out_of = score_text.split('/')
            score = float(score)
            out_of = int(out_of)
        except ValueError:
            continue
        if out_of not in [5, 10, 100] or media == '' or len(media) > 30:
            continue
        # 跳過不是媒體名稱的東西（玩家帳號、非英文名稱等）
        if not media[0].isascii() or not media[0].isupper() or '_' in media:
            continue
        if any(ch.isdigit() for ch in media):
            continue
        media = MEDIA_ALIAS.get(media, media)
        results.append((media, round(score * 100 / out_of)))  # 換算成 0-100 分
    return results


media = [{'name': 'Metacritic', 'media_type': 'aggregator', 'owner': 'Fandom'}]
reviews = []
for appid, game_id in game_id_of.items():
    g = selected[appid]
    if g['metacritic_score']:
        reviews.append({'game_id': game_id, 'media_name': 'Metacritic', 'score': g['metacritic_score'],
                        'review_date': None, 'url': g['metacritic_url'] or None})
    for media_name, score in parse_press_quotes(g['reviews']):
        media.append({'name': media_name, 'media_type': 'publication', 'owner': MEDIA_OWNER.get(media_name)})
        reviews.append({'game_id': game_id, 'media_name': media_name, 'score': score,
                        'review_date': None, 'url': None})


# ============================================================
# achievement（Steam Community 成就頁面，每款遊戲最多 30 個）
# ============================================================

achievements = []
for appid, ach_list in achievement_pages.items():
    if appid not in game_id_of:
        continue
    count = 0
    for name, description in ach_list:
        if not name or count >= 30:
            continue
        achievements.append({'game_id': game_id_of[appid], 'ach_name': name, 'description': description})
        count += 1


FIRST_NAMES = ['Emma', 'Liam', 'Olivia', 'Noah', 'Ava', 'Ethan', 'Mia', 'Lucas', 'Chloe', 'Ryan', 'Grace', 'Kevin',
               'Amy', 'Jason', 'Ivy', 'Eric', 'Sophie', 'David', 'Lily', 'Daniel', 'Hannah', 'Leo', 'Zoe', 'Brian']
LAST_NAMES = ['Chen', 'Lin', 'Wang', 'Smith', 'Johnson', 'Lee', 'Brown', 'Garcia', 'Wu', 'Tsai', 'Huang', 'Taylor',
              'Kim', 'Clark', 'Lopez', 'Hall', 'Young', 'Wright', 'Hsu', 'Liu']


def random_name():
    return random.choice(FIRST_NAMES) + ' ' + random.choice(LAST_NAMES)


players = []
for player_id in range(1, 151):
    name = random_name()
    email = name.lower().replace(' ', '.') + str(player_id) + '@example.com'
    join_date = random_date(date(2012, 1, 1), date(2025, 12, 31))
    players.append({'player_id': player_id, 'name': name, 'email': email, 'join_date': join_date})

join_date_of = {p['player_id']: p['join_date'] for p in players}
player_ids = list(join_date_of)

friend_since = {}
for player_id in player_ids:
    count = random.randint(1, 3)
    others = [p for p in player_ids if p != player_id]
    for friend_id in random.sample(others, count):
        if (player_id, friend_id) not in friend_since:
            since = random_date(max(join_date_of[player_id], join_date_of[friend_id]))
            friend_since[(player_id, friend_id)] = since
            friend_since[(friend_id, player_id)] = since

friends = [{'user_id': u, 'friend_id': f, 'since': s} for (u, f), s in friend_since.items()]


popularity = {game_id: selected[appid]['positive'] for appid, game_id in game_id_of.items()}

all_game_ids = [g['game_id'] for g in games]
popular_games = sorted(all_game_ids, key=lambda gid: popularity[gid], reverse=True)[:100]
other_games = [gid for gid in all_game_ids if gid not in popular_games]

price_of = {row['game_id']: row['price'] for row in available_on}
release_year_of = {g['game_id']: g['release_year'] for g in games}
achievement_names = {}
for a in achievements:
    achievement_names.setdefault(a['game_id'], []).append(a['ach_name'])

owns = []
unlocks = []
wishlist = []
for player_id in player_ids:
    my_games = random.sample(popular_games, random.randint(5, 25))
    my_games += random.sample(other_games, random.randint(0, 10))

    for game_id in my_games:
        earliest = max(join_date_of[player_id], date(release_year_of[game_id], 1, 1))
        purchase_date = random_date(earliest)
        if random.random() < 0.2:
            hours, status, rating = 0, 'not_started', None
        else:
            hours = round(random.uniform(0.5, 200), 1)
            status = random.choice(['playing', 'completed', 'dropped'])
            rating = random.randint(1, 10)
        owns.append({'player_id': player_id, 'game_id': game_id, 'purchase_date': purchase_date,
                     'price_paid': price_of[game_id], 'play_hours': hours, 'status': status, 'my_rating': rating})

        names = achievement_names.get(game_id, [])
        if hours > 0 and names:
            for ach_name in random.sample(names, random.randint(0, len(names))):
                unlocks.append({'player_id': player_id, 'game_id': game_id, 'ach_name': ach_name,
                                'unlock_date': random_date(purchase_date)})

    not_owned = [gid for gid in all_game_ids if gid not in my_games]
    for game_id in random.sample(not_owned, random.randint(0, 5)):
        earliest = max(join_date_of[player_id], date(release_year_of[game_id], 1, 1))
        wishlist.append({'player_id': player_id, 'game_id': game_id, 'added_date': random_date(earliest)})


ROLES = ['programmer', 'designer', 'artist', 'producer', 'writer', 'composer', 'QA tester']
companies_of_game = {}
for d in develops:
    companies_of_game.setdefault(d['game_id'], []).append(d['company_id'])

developers = []
works_on = []
employment = []
for dev_id in range(1, 151):
    developers.append({'dev_id': dev_id, 'name': random_name()})
    for game_id in random.sample(all_game_ids, random.randint(1, 3)):
        works_on.append({'dev_id': dev_id, 'game_id': game_id, 'role': random.choice(ROLES)})
        year = release_year_of[game_id]
        start_date = random_date(date(year - 4, 1, 1), date(year, 1, 1))
        end_date = None if random.random() < 0.4 else random_date(date(year, 6, 1))
        employment.append({'dev_id': dev_id, 'company_id': random.choice(companies_of_game[game_id]),
                           'start_date': start_date, 'end_date': end_date})

release_date_of = {game_id: datetime.strptime(selected[appid]['release_date'], '%b %d, %Y').date()
                   for appid, game_id in game_id_of.items()}
for review in reviews:
    start = release_date_of[review['game_id']]
    review['review_date'] = random_date(start, min(start + timedelta(days=30), TODAY))


# ============================================================
# 輸出 CSV
# ============================================================

tables = {
    'player': (players, ['player_id']),
    'game': (games, ['game_id']),
    'game_genre': (game_genre, ['game_id', 'genre']),
    'platform': (platforms, ['name']),
    'media': (media, ['name']),
    'developer': (developers, ['dev_id']),
    'company': (list(companies.values()), ['company_id']),
    'achievement': (achievements, ['game_id', 'ach_name']),
    'friend': (friends, ['user_id', 'friend_id']),
    'wishlist': (wishlist, ['player_id', 'game_id']),
    'owns': (owns, ['player_id', 'game_id']),
    'unlocks': (unlocks, ['player_id', 'game_id', 'ach_name']),
    'available_on': (available_on, ['game_id', 'platform_name']),
    'reviews': (reviews, ['game_id', 'media_name']),
    'works_on': (works_on, ['dev_id', 'game_id']),
    'employment': (employment, ['dev_id', 'company_id']),
    'develops': (develops, ['game_id', 'company_id']),
    'acquires': (acquires, ['subsidiary_id']),
}

os.makedirs('data', exist_ok=True)
for name, (rows, primary_key) in tables.items():
    df = pd.DataFrame(rows)
    df = df.drop_duplicates(subset=primary_key)  # 主鍵重複的只留第一筆
    df = df.convert_dtypes()  # 有 NULL 的整數欄位才不會變成 7.0
    df.to_csv('data/' + name + '.csv', index=False)
    print(name.ljust(13), len(df))
