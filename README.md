# 初始資料集

`data/` 每張表一個 CSV（共 18 個檔案，第一列為欄位名稱，空白代表 NULL）。

```bash
python3 fetch.py   # 下載真實資料到 raw/（約 20 分鐘，不需 API key）
python3 build.py   # 產生 data/*.csv；亂數種子固定為 42，每次執行結果相同
```

只使用 Python 3 標準函式庫。

`raw/games.json`（約 1 GB）太大，沒有放進 repo。它只用來挑選遊戲，結果已存在 `raw/selected.json`，所以跑 `build.py` 不需要它。若要從頭重新挑選，刪除 `raw/selected.json` 後執行 `fetch.py`，會自動從 [Hugging Face](https://huggingface.co/datasets/FronkonGames/steam-games-dataset) 下載 `games.json`。

## 真實資料來源

| 來源 | 用途 |
|---|---|
| [Steam Games Dataset](https://huggingface.co/datasets/FronkonGames/steam-games-dataset)（`games.json`） | game、game_genre、發行商、develops、公司名稱、價格、Windows／Mac／Linux 支援、Metacritic 分數與網址、商店頁面上的媒體評語 |
| [Steam Store appdetails](https://store.steampowered.com/api/appdetails?appids=1091500) | 各平台的最低 RAM、GPU、硬碟空間 |
| [Steam Community 成就頁面](https://steamcommunity.com/stats/1091500/achievements) | 成就名稱與描述 |
| [Wikidata SPARQL](https://query.wikidata.org) | 公司的 founded_year、owner、is_active；母公司（acquires） |
| Wikipedia | Riot Games 自家遊戲及其平台（未在 Steam 上架） |

遊戲範圍：Steam 評論數最多的 250 款、80 款 Mac 恐怖遊戲、6 款 Riot Forge 遊戲，另手動加入 5 款 Riot 遊戲。

## 各表說明

| 表 | 筆數 | 資料 | 說明 |
|---|---:|---|---|
| player | 150 | 合成 | 個人資料不公開。Email 使用 `@example.com` |
| game | 324 | 真實 | age_rating = Steam 的年齡限制 |
| game_genre | 971 | 真實 | Steam 類型。「Horror」不是 Steam 類型，取自玩家標籤 |
| platform | 7 | 真實 | 見下方 |
| media | 54 | 真實 | 見下方。只有主要媒體的 owner 是手動填入 |
| developer | 150 | 合成 | 個別開發人員姓名不公開 |
| company | 915 | 真實 | 在 Wikidata 找不到的公司（271 家）其 founded_year、owner、is_active 為 NULL；找得到的也可能缺部分欄位 |
| achievement | 1,582 | 真實 | 前 60 款有成就的遊戲，每款最多 30 個 |
| friend | 630 | 合成 | 每段好友關係雙向各存一筆 |
| wishlist | 377 | 合成 | 只含玩家未擁有的遊戲 |
| owns | 3,221 | 合成 | 熱門遊戲較常被擁有。my_rating 接近該遊戲的 Metacritic 分數 |
| unlocks | 4,506 | 合成 | 只針對已擁有且 play_hours > 0 的遊戲，時數越多解鎖越多 |
| available_on | 593 | 真實 | price 為抓取當時的 Steam 價格。RAM 與硬碟單位為 GB。Riot 遊戲價格為 0、需求為 NULL |
| reviews | 383 | 真實 | Metacritic，加上 Steam 頁面引用的媒體分數（如「9.4/10 – IGN」），分數換算為 0–100。來源沒有 review_date，故為 NULL；只有 Metacritic 有 url |
| works_on | 294 | 合成 | |
| employment | 293 | 合成 | 任職公司為該遊戲的開發公司，任職起始早於遊戲發行 |
| develops | 419 | 真實 | |
| acquires | 447 | 真實 | Wikidata「parent organization」。有多個時取最新的。Wikidata 無日期時 acquire_date 為 NULL。Riot Forge → Riot Games 為手動加入 |

**不足 100 筆的表**

- **platform（7）：** 我們的遊戲上架的平台（Windows、Mac、Linux、iOS、Android、PlayStation、Xbox）。現實中的平台本來就不到 100 個。
- **media（54）：** 資料中所有有評論的媒體，真實資料中沒有更多。

**為範例查詢設計的合成資料：** John、Steve、Mike 是唯一使用這些名字的玩家。Steve 有 4 款遊玩時數為 0 的遊戲。Mike 至少有 12 位好友。John 擁有 3 款 Mac 恐怖遊戲，讓 query a 有遊戲可排除。
