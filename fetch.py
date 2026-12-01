"""Fetch real data (no API key needed) into raw/. Re-running skips what is already cached."""
import json, os, re, time, urllib.parse, urllib.request

RAW = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'raw')


def get(url, headers={'User-Agent': 'Mozilla/5.0'}):
    for i in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120) as r:
                return r.read().decode('utf-8')
        except Exception as e:  # rate limited or network error: back off and retry
            print('retry', url, e)
            time.sleep(30 * (i + 1))
    raise RuntimeError(url)


def cached(name, default):
    path = f'{RAW}/{name}'
    return json.load(open(path)) if os.path.exists(path) else default


def save(name, obj):
    json.dump(obj, open(f'{RAW}/{name}', 'w'), ensure_ascii=False)


# 1. Pick games from the Steam Games Dataset: 250 most-reviewed + 80 Mac horror games + Riot Forge games
os.makedirs(RAW, exist_ok=True)
if not os.path.exists(f'{RAW}/selected.json'):
    if not os.path.exists(f'{RAW}/games.json'):  # 1 GB
        urllib.request.urlretrieve('https://huggingface.co/datasets/FronkonGames/steam-games-dataset/resolve/main/games.json',
                                   f'{RAW}/games.json')
    games = json.load(open(f'{RAW}/games.json'))
    usable = [a for a, g in games.items() if g['positive'] and g['developers'] and g['publishers'] and g['genres']]
    usable.sort(key=lambda a: -games[a]['positive'])
    horror = [a for a in usable if 'Horror' in games[a]['tags'] and games[a]['mac']]
    riot = [a for a in usable if {'Riot Forge', 'Riot Games'} & set(games[a]['publishers'])]
    keys = ['name', 'release_date', 'required_age', 'price', 'windows', 'mac', 'linux', 'metacritic_score',
            'metacritic_url', 'reviews', 'achievements', 'positive', 'developers', 'publishers', 'genres']
    sel = {a: {k: games[a][k] for k in keys} | {'horror': 'Horror' in games[a]['tags']}
           for a in dict.fromkeys(usable[:250] + horror[:80] + riot)}
    save('selected.json', sel)
    del games
sel = cached('selected.json', {})

# 2. Minimum requirements per platform (Steam Store appdetails)
req = cached('requirements.json', {})
for a in sel:
    if a in req:
        continue
    d = json.loads(get(f'https://store.steampowered.com/api/appdetails?appids={a}&cc=us&l=en'))[a].get('data', {})
    req[a] = {p: (d.get(f'{p}_requirements') or {}).get('minimum', '') if isinstance(d.get(f'{p}_requirements'), dict) else ''
              for p in ('pc', 'mac', 'linux')}
    save('requirements.json', req)
    time.sleep(1.5)

# 3. Achievements (name, description) from the public Steam Community page, first 60 games that have any
ach = cached('achievements.json', {})
def find_achievements(x):  # walk the page's embedded JSON, collect every object that has an api_name
    if isinstance(x, dict):
        return [[x['name'], x.get('description')]] if 'api_name' in x else find_achievements(list(x.values()))
    return [y for v in x for y in find_achievements(v)] if isinstance(x, list) else []


for a in [a for a in sel if sel[a]['achievements']][:60]:
    if a in ach:
        continue
    html = get(f'https://steamcommunity.com/stats/{a}/achievements/?l=english')
    m = re.search(r'id="valve-ssr-data"[^>]*>(.*?)</script>', html, re.S)  # missing if the page has no list
    ach[a] = find_achievements(json.loads(json.loads(m[1])['renderContext']['queryData'])) if m else []
    save('achievements.json', ach)
    time.sleep(1.5)

# 4. Company info and parent companies from Wikidata
SPARQL = {
    'wd_company.json': '''SELECT ?c ?cLabel (MIN(YEAR(?inc)) AS ?founded) (SAMPLE(?dis) AS ?dissolved) (SAMPLE(?ownL) AS ?owner)
WHERE { VALUES ?t {wd:Q210167 wd:Q1137109} ?c wdt:P31 ?t.
  OPTIONAL{?c wdt:P571 ?inc} OPTIONAL{?c wdt:P576 ?dis}
  OPTIONAL{?c wdt:P127 ?own. ?own rdfs:label ?ownL FILTER(lang(?ownL)="en")}
  SERVICE wikibase:label{bd:serviceParam wikibase:language "en".} } GROUP BY ?c ?cLabel''',
    'wd_parent.json': '''SELECT ?s ?sLabel ?p ?pLabel ?start
WHERE { ?s wdt:P31/wdt:P279* wd:Q210167; p:P749 ?st. ?st ps:P749 ?p. OPTIONAL{?st pq:P580 ?start}
  SERVICE wikibase:label{bd:serviceParam wikibase:language "en".} }''',
}
for name, q in SPARQL.items():
    if not os.path.exists(f'{RAW}/{name}'):
        url = 'https://query.wikidata.org/sparql?' + urllib.parse.urlencode({'query': q, 'format': 'json'})
        rows = json.loads(get(url, {'User-Agent': 'course-db-project/1.0'}))['results']['bindings']
        save(name, [{k: v['value'] for k, v in r.items()} for r in rows])
print('done')
