"""Build the 18 tables as CSV in data/ from raw/ (real data) plus seeded random values (synthetic data)."""
import csv, json, math, os, random, re
from collections import Counter
from datetime import date, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
load = lambda n: json.load(open(f'{BASE}/raw/{n}'))
sel, req, ach = load('selected.json'), load('requirements.json'), load('achievements.json')
rnd = random.Random(42)
TODAY = date(2026, 11, 30)
T = {}  # table name -> (header, rows)


def rdate(a, b=TODAY):
    return a + timedelta(rnd.randint(0, max(0, (b - a).days)))


# ---------- company + acquires (real: Steam + Wikidata) ----------
norm = lambda s: ' '.join(re.sub(r'\b(inc|ltd|llc|corp|corporation|co|gmbh|limited|sa)\b|[^\w ]', ' ', s.lower()).split())
wd = {norm(r['cLabel']): r for r in load('wd_company.json')}
company = {}  # norm name -> row


def cid(name):
    k = norm(name)
    if k not in company:
        w = wd.get(k, {})
        active = None if not w else int('dissolved' not in w)
        company[k] = [len(company) + 1, name, w.get('founded'), w.get('owner'), active]
    return company[k][0]


# current parent of each subsidiary = relation with the latest start date
parent = {}
for r in sorted(load('wd_parent.json'), key=lambda r: r.get('start', '')):
    if not re.fullmatch(r'Q\d+', r['sLabel']) and not re.fullmatch(r'Q\d+', r['pLabel']):
        parent[r['sLabel']] = (r['pLabel'], r.get('start', '')[:10] or None)
parent['Riot Forge'] = ('Riot Games', None)  # Riot's publishing label, not in Wikidata
acquires = {}
for s, (p, d) in parent.items():
    q, path = p, set()
    while q in parent and q != s and q not in path:  # walk up the chain; skip relations that form a cycle
        path.add(q)
        q = parent[q][0]
    if q != s:
        acquires[cid(s)] = [cid(s), cid(p), d]

# ---------- game, game_genre, develops (real: Steam; Riot's own games added by hand from Wikipedia) ----------
RIOT = [  # title, year, age, genres, platforms
    ('League of Legends', 2009, 13, ['Strategy', 'Free To Play'], ['windows', 'mac']),
    ('Teamfight Tactics', 2019, 13, ['Strategy', 'Free To Play'], ['windows', 'mac', 'ios', 'android']),
    ('Legends of Runeterra', 2020, 13, ['Strategy', 'Card Game', 'Free To Play'], ['windows', 'ios', 'android']),
    ('VALORANT', 2020, 16, ['Action', 'Free To Play'], ['windows', 'playstation', 'xbox']),
    ('2XKO', 2025, 13, ['Action', 'Fighting', 'Free To Play'], ['windows', 'playstation', 'xbox']),
]
games, genres, develops, avail = [], [], [], []
gid = {}  # steam appid -> game_id
for a, g in sel.items():
    year = int(re.search(r'\d{4}', g['release_date'])[0])
    if year > TODAY.year:
        continue
    gid[a] = len(games) + 1
    games.append([gid[a], g['name'], year, g['required_age'], cid(g['publishers'][0])])
    genres += [[gid[a], x] for x in dict.fromkeys(g['genres'] + ['Horror'] * g['horror'])]
    develops += [[gid[a], c] for c in dict.fromkeys(cid(d) for d in g['developers'])]
for title, year, age, gs, plats in RIOT:
    i = len(games) + 1
    games.append([i, title, year, age, cid('Riot Games')])
    genres += [[i, x] for x in gs]
    develops.append([i, cid('Riot Games')])
    avail += [[i, p, 0, None, None, None] for p in plats]

# ---------- platform, available_on (real: Steam Store requirements) ----------
PLATFORMS = [['windows', 'pc'], ['mac', 'pc'], ['linux', 'pc'], ['ios', 'phone'], ['android', 'phone'],
             ['playstation', 'console'], ['xbox', 'console']]


def size_gb(text, label):
    m = re.search('(?:' + label + r')[^:\n]*:\s*([\d.]+)\s*(GB|MB|TB)', text, re.I)
    return None if not m else round(float(m[1]) * {'GB': 1, 'MB': 1 / 1024, 'TB': 1024}[m[2].upper()], 2)


for a, i in gid.items():
    for plat, key in (('windows', 'pc'), ('mac', 'mac'), ('linux', 'linux')):
        if sel[a][plat]:
            t = re.sub(r'<[^>]+>', '\n', req[a][key])
            gpu = re.search(r'(?:Graphics|Video Card|GPU)[^:\n]*:\s*([^\n]+)', t, re.I)
            avail.append([i, plat, sel[a]['price'], size_gb(t, 'Memory|RAM'),
                          gpu[1].strip()[:100] if gpu else None, size_gb(t, 'Storage|Hard (?:Drive|Disk)|Disk')])

# ---------- media, reviews (real: Metacritic score/url + press quotes on the Steam page) ----------
OWNERS = {'Metacritic': 'Fandom', 'IGN': 'Ziff Davis', 'PC Gamer': 'Future plc', 'GameSpot': 'Fandom',
          'Eurogamer': 'IGN Entertainment', 'Destructoid': 'Gamurs', 'Polygon': 'Valnet', 'Game Informer': 'Gamer Media',
          'GamesRadar+': 'Future plc', 'Rock Paper Shotgun': 'IGN Entertainment', 'PCGamesN': 'Network N',
          'Push Square': 'Hookshot Media', 'Nintendo Life': 'Hookshot Media', 'VG247': 'Gamer Network'}
media, reviews = {'Metacritic': ['Metacritic', 'aggregator', 'Fandom']}, {}
quote = re.compile(r'(\d+(?:\.\d+)?)\s*/\s*(10|100|5)\s*[–—-]\s*([A-Z][\w+&.\' ]{1,30}?)\s*(?=[“"]|$)')
key = lambda m: re.sub(r'[^a-z]', '', m.lower())
quotes = {a: [(s, sc, m.strip()) for s, sc, m in quote.findall(sel[a]['reviews']) if not re.search(r'[_\d]', m)] for a in gid}
spelling = Counter(m for q in quotes.values() for *_, m in q)  # same outlet spelled differently -> most common spelling
canon = {key(m): m for m, _ in reversed(spelling.most_common())}
for a, i in gid.items():
    g = sel[a]
    if g['metacritic_score']:
        reviews[i, 'Metacritic'] = [i, 'Metacritic', g['metacritic_score'], None, g['metacritic_url'] or None]
    for s, scale, m in quotes[a]:
        m = canon[key(m)]
        media.setdefault(m, [m, 'publication', OWNERS.get(m)])
        reviews.setdefault((i, m), [i, m, round(float(s) * 100 / int(scale)), None, None])  # score on a 0-100 scale

# ---------- achievement (real: Steam Community, first 30 per game) ----------
achievement = {}
for a, lst in ach.items():
    if a not in gid:
        continue
    for n, d in [x for x in lst if x[0]][:30]:
        achievement.setdefault((gid[a], n), [gid[a], n, d or None])

# ---------- player, friend (synthetic) ----------
FIRST = ['Emma', 'Liam', 'Olivia', 'Noah', 'Ava', 'Ethan', 'Mia', 'Lucas', 'Chloe', 'Ryan', 'Grace', 'Kevin', 'Amy',
         'Jason', 'Ivy', 'Eric', 'Sophie', 'David', 'Lily', 'Daniel', 'Hannah', 'Leo', 'Zoe', 'Brian']
LAST = ['Chen', 'Lin', 'Wang', 'Smith', 'Johnson', 'Lee', 'Brown', 'Garcia', 'Wu', 'Tsai', 'Huang', 'Taylor',
        'Kim', 'Clark', 'Lopez', 'Hall', 'Young', 'Wright', 'Hsu', 'Liu']
players = [[i + 1, n, None, rdate(date(2012, 1, 1), date(2025, 12, 31))]
           for i, n in enumerate(['John Miller', 'Steve Parker', 'Mike Turner'] +
                                 [f'{rnd.choice(FIRST)} {rnd.choice(LAST)}' for _ in range(147)])]
for p in players:
    p[2] = f"{p[1].replace(' ', '.').lower()}{p[0]}@example.com"
JOHN, STEVE, MIKE = 1, 2, 3
join = {p[0]: p[3] for p in players}

friends = {}
for p in join:
    for q in rnd.sample([x for x in join if x != p], 12 if p == MIKE else rnd.randint(1, 3)):
        since = rdate(max(join[p], join[q]))
        friends.setdefault((p, q), since)
        friends.setdefault((q, p), friends[p, q])  # stored in both directions

# ---------- owns, wishlist, unlocks (synthetic; weighted towards popular games) ----------
info = {i: (sel[a]['price'], sel[a]['metacritic_score'], sel[a]['positive']) for a, i in gid.items()}
info |= {g[0]: (0, 0, 10 ** 6) for g in games[len(gid):]}  # Riot games: free and popular
year_of = {g[0]: g[2] for g in games}
ids = list(info)
weight = [math.sqrt(info[i][2]) for i in ids]
horror_mac = [gid[a] for a in gid if sel[a]['horror'] and sel[a]['mac']]

owns, wishlist, unlocks = [], [], []
for p, joined in join.items():
    mine, n_own = set(), rnd.randint(5, 40)
    while len(mine) < n_own:
        mine.add(rnd.choices(ids, weight)[0])
    if p == JOHN:
        mine |= set(horror_mac[:3])  # John owns a few Mac horror games, so query a has something to exclude
    for n, g in enumerate(sorted(mine)):
        price, mc, _ = info[g]
        bought = rdate(max(joined, date(year_of[g], 1, 1)))
        hours = 0 if rnd.random() < 0.2 or (p == STEVE and n < 4) else round(rnd.lognormvariate(3, 1.2), 1)
        status = 'not_started' if hours == 0 else rnd.choices(['playing', 'completed', 'dropped'], [4, 3, 2])[0]
        rating = None if hours == 0 or rnd.random() < 0.25 else min(10, max(1, round(rnd.gauss(mc / 10 if mc else 7, 1.5))))
        owns.append([p, g, bought, round(price * rnd.choice([1, 1, 0.75, 0.5]), 2), hours, status, rating])
        names = [k[1] for k in achievement if k[0] == g]
        for n_ach in rnd.sample(names, int(len(names) * min(1, hours / 60) * rnd.random())):
            unlocks.append([p, g, n_ach, rdate(bought)])
    for g in rnd.sample([x for x in ids if x not in mine], rnd.randint(0, 5)):
        wishlist.append([p, g, rdate(max(joined, date(year_of[g], 1, 1)))])

# ---------- developer, works_on, employment (synthetic people at real companies) ----------
ROLES = ['programmer', 'designer', 'artist', 'producer', 'writer', 'composer', 'QA tester']
dev_of = {}
for g, c in develops:
    dev_of.setdefault(g, []).append(c)
developers, works_on, employment = [], [], {}
for d in range(1, 151):
    developers.append([d, f'{rnd.choice(FIRST)} {rnd.choice(LAST)}'])
    for g in rnd.sample(ids, rnd.randint(1, 3)):
        works_on.append([d, g, rnd.choice(ROLES)])
        c = rnd.choice(dev_of[g])
        start = rdate(date(year_of[g] - 4, 1, 1), date(year_of[g], 1, 1))
        end = None if rnd.random() < 0.4 else rdate(date(year_of[g], 6, 1))
        employment.setdefault((d, c), [d, c, start, end])

# ---------- write CSVs ----------
T = {
    'player': ('player_id,name,email,join_date', players),
    'game': ('game_id,title,release_year,age_rating,publisher_id', games),
    'game_genre': ('game_id,genre', genres),
    'platform': ('name,type', PLATFORMS),
    'media': ('name,media_type,owner', media.values()),
    'developer': ('dev_id,name', developers),
    'company': ('company_id,name,founded_year,owner,is_active', company.values()),
    'achievement': ('game_id,ach_name,description', achievement.values()),
    'friend': ('user_id,friend_id,since', [[*k, v] for k, v in friends.items()]),
    'wishlist': ('player_id,game_id,added_date', wishlist),
    'owns': ('player_id,game_id,purchase_date,price_paid,play_hours,status,my_rating', owns),
    'unlocks': ('player_id,game_id,ach_name,unlock_date', unlocks),
    'available_on': ('game_id,platform_name,price,min_ram,min_gpu,disk_space', avail),
    'reviews': ('game_id,media_name,score,review_date,url', reviews.values()),
    'works_on': ('dev_id,game_id,role', works_on),
    'employment': ('dev_id,company_id,start_date,end_date', employment.values()),
    'develops': ('game_id,company_id', develops),
    'acquires': ('subsidiary_id,parent_id,acquire_date', acquires.values()),
}
os.makedirs(f'{BASE}/data', exist_ok=True)
for name, (header, rows) in T.items():
    rows = list(rows)
    with open(f'{BASE}/data/{name}.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(header.split(','))
        w.writerows([['' if v is None else v for v in r] for r in rows])
    print(f'{name:13} {len(rows)}')
