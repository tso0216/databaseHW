# fetch.py
# 下載真實資料到 raw/ 資料夾，不需要 API key。
# 已經下載過的資料會存在 raw/，重新執行時會跳過，不會重抓。

import json
import os
import re
import time
import urllib.parse
import urllib.request

RAW_DIR = 'raw'
GAMES_JSON_URL = 'https://huggingface.co/datasets/FronkonGames/steam-games-dataset/resolve/main/games.json'


def download(url, user_agent='Mozilla/5.0'):
    # 被擋或網路錯誤時，等一下再試，最多試 5 次
    for i in range(5):
        try:
            request = urllib.request.Request(url, headers={'User-Agent': user_agent})
            with urllib.request.urlopen(request, timeout=120) as response:
                return response.read().decode('utf-8')
        except Exception as e:
            print('retry', url, e)
            time.sleep(30 * (i + 1))
    raise RuntimeError('download failed: ' + url)


def read_json(filename, default):
    path = os.path.join(RAW_DIR, filename)
    if not os.path.exists(path):
        return default
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def write_json(filename, data):
    with open(os.path.join(RAW_DIR, filename), 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)


os.makedirs(RAW_DIR, exist_ok=True)


# ===== 1. 從 Steam Games Dataset 挑遊戲 =====
# 好評數最多的 250 款（同名遊戲只留一款）
if not os.path.exists(os.path.join(RAW_DIR, 'selected.json')):
    games_path = os.path.join(RAW_DIR, 'games.json')
    if not os.path.exists(games_path):  # 約 1 GB
        urllib.request.urlretrieve(GAMES_JSON_URL, games_path)
    with open(games_path, encoding='utf-8') as f:
        all_games = json.load(f)

    # 只留資料完整的遊戲，依好評數由多到少排序
    usable = []
    for appid, g in all_games.items():
        if g['positive'] and g['developers'] and g['publishers'] and g['genres']:
            usable.append(appid)
    usable.sort(key=lambda appid: all_games[appid]['positive'], reverse=True)

    keep_fields = ['name', 'release_date', 'required_age', 'price', 'windows', 'mac', 'linux',
                   'metacritic_score', 'metacritic_url', 'reviews', 'achievements', 'positive',
                   'developers', 'publishers', 'genres']
    # 同一款遊戲在 Steam 上可能有好幾個 AppID（例如 Rainbow Six Siege 有 5 個），名稱相同的只留好評數最多的那一個
    selected = {}
    seen_names = set()
    for appid in usable:
        g = all_games[appid]
        name = ' '.join(g['name'].replace('®', '').replace('™', '').lower().split())
        if name in seen_names:
            continue
        seen_names.add(name)
        selected[appid] = {field: g[field] for field in keep_fields}
        if len(selected) == 250:
            break
    write_json('selected.json', selected)
    del all_games

selected = read_json('selected.json', {})


# ===== 2. 各平台的最低需求（Steam Store appdetails）=====
requirements = read_json('requirements.json', {})
for appid in selected:
    if appid in requirements:
        continue
    url = 'https://store.steampowered.com/api/appdetails?appids=' + appid + '&cc=us&l=en'
    data = json.loads(download(url))[appid].get('data', {})

    requirements[appid] = {}
    for platform in ['pc', 'mac', 'linux']:
        req = data.get(platform + '_requirements')
        # 沒有需求時 Steam 會回傳空的 list，不是 dict
        if isinstance(req, dict):
            requirements[appid][platform] = req.get('minimum', '')
        else:
            requirements[appid][platform] = ''

    write_json('requirements.json', requirements)
    time.sleep(1.5)


# ===== 3. 成就名稱與描述（Steam Community 成就頁面）=====
# 所有有成就的遊戲都抓
achievements = read_json('achievements.json', {})
games_with_achievements = [appid for appid in selected if selected[appid]['achievements']]
for appid in games_with_achievements:
    if appid in achievements:
        continue
    html = download('https://steamcommunity.com/stats/' + appid + '/achievements/?l=english')
    achievements[appid] = []

    # 成就清單放在頁面裡 id="valve-ssr-data" 的 JSON 中
    match = re.search(r'id="valve-ssr-data"[^>]*>(.*?)</script>', html, re.S)
    if match:
        page_data = json.loads(json.loads(match.group(1))['renderContext']['queryData'])
        for query in page_data['queries']:
            query_data = query['state']['data']
            if not query_data or 'groups' not in query_data:
                continue
            for group in query_data['groups']:
                for a in group['achievements']:
                    achievements[appid].append([a['name'], a.get('description')])

    write_json('achievements.json', achievements)
    time.sleep(1.5)


# ===== 4. 公司資料與母公司（Wikidata SPARQL）=====
# 公司：成立年份、擁有者、是否已解散
COMPANY_QUERY = '''
SELECT ?c ?cLabel (MIN(YEAR(?inc)) AS ?founded) (SAMPLE(?dis) AS ?dissolved) (SAMPLE(?ownL) AS ?owner)
WHERE {
  VALUES ?type { wd:Q210167 wd:Q1137109 }
  ?c wdt:P31 ?type.
  OPTIONAL { ?c wdt:P571 ?inc }
  OPTIONAL { ?c wdt:P576 ?dis }
  OPTIONAL { ?c wdt:P127 ?own. ?own rdfs:label ?ownL FILTER(lang(?ownL) = "en") }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}
GROUP BY ?c ?cLabel
'''

# 母公司（parent organization）與開始日期
PARENT_QUERY = '''
SELECT ?s ?sLabel ?p ?pLabel ?start
WHERE {
  ?s wdt:P31/wdt:P279* wd:Q210167;
     p:P749 ?st.
  ?st ps:P749 ?p.
  OPTIONAL { ?st pq:P580 ?start }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}
'''

for filename, query in [('wd_company.json', COMPANY_QUERY), ('wd_parent.json', PARENT_QUERY)]:
    if os.path.exists(os.path.join(RAW_DIR, filename)):
        continue
    url = 'https://query.wikidata.org/sparql?' + urllib.parse.urlencode({'query': query, 'format': 'json'})
    result = json.loads(download(url, user_agent='course-db-project/1.0'))
    rows = []
    for binding in result['results']['bindings']:
        row = {}
        for key, value in binding.items():
            row[key] = value['value']
        rows.append(row)
    write_json(filename, rows)

print('done')
