import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path

from flask import Flask, redirect, render_template, request, session, url_for
from markupsafe import Markup

app = Flask(__name__)
app.secret_key = 'gamedb-final-project'

DB = Path(__file__).parent / 'gamedb.sqlite3'


def dict_row(cursor, row):
    return {col[0]: value for col, value in zip(cursor.description, row)}


def connect():
    conn = sqlite3.connect(DB)
    conn.row_factory = dict_row
    conn.execute('PRAGMA foreign_keys = ON')
    return conn


def query(sql, params=None):
    with closing(connect()) as conn:
        return conn.execute(sql, params or ()).fetchall()


def query_one(sql, params=None):
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(*statements):
    """Run (sql, params) pairs in one transaction."""
    with closing(connect()) as conn, conn:
        for sql, params in statements:
            conn.execute(sql, params)


@app.template_filter('money')
def money(value):
    if value is None:
        return '-'
    return 'Free' if value == 0 else f'${value:.2f}'


@app.template_filter('age')
def age(value):
    return f'{value}+' if value else 'All'


@app.template_filter('rating')
def rating(value):
    return '-' if value is None else f'{value:.1f}'


@app.template_filter('stars')
def stars(value):
    if value is None:
        return '-'
    return Markup(f'<span class="stars" title="{value:.1f} / 10">'
                  f'<span style="width: {float(value) * 10:.0f}%">★★★★★</span>★★★★★</span>')


@app.template_filter('platforms')
def platforms(value):
    names = {'windows': 'Windows', 'mac': 'macOS', 'linux': 'Linux'}
    return ', '.join(names.get(p, p) for p in (value or '').split(', ') if p)


def current_player():
    return session.get('player_id', 1)


@app.context_processor
def inject_players():
    players = query('SELECT player_id, name, email, join_date FROM player ORDER BY name')
    return {'players': players, 'player_id': current_player()}


@app.template_global()
def url_with(**changes):
    args = request.args.to_dict()
    args.update(changes)
    return url_for(request.endpoint, **request.view_args, **args)


@app.post('/player')
def set_player():
    session['player_id'] = int(request.form['player_id'])
    return redirect(request.referrer or url_for('games'))


@app.get('/')
def index():
    return redirect(url_for('games'))


@app.errorhandler(404)
def not_found(error):
    return render_template('message.html', message='Page not found.'), 404


def to_number(text):
    try:
        return float(text)
    except ValueError:
        return None


SORT_COLUMNS = {
    'title': 'i.title',
    'year': 'i.release_year',
    'publisher': 'i.publisher',
    'rating': 'i.avg_rating',
    'price': 'i.price',
}
PAGE_SIZES = [10, 25, 50, 100]


@app.get('/games')
def games():
    a = request.args
    f = {key: a.get(key, '').strip() for key in
         ('title', 'genre', 'year_from', 'year_to', 'publisher', 'ram', 'disk', 'stars', 'min_ratings', 'max_price')}
    f['platforms'] = [p for p in a.getlist('platform') if p]
    f['subs'] = a.get('subs') == 'on'
    f['hide_owned'] = a.get('hide_owned') == 'on'
    nums = {key: to_number(f[key]) for key in ('year_from', 'year_to', 'ram', 'disk', 'min_ratings', 'max_price')}

    where = ['1 = 1']
    params = {'player_id': current_player(), 'publisher': f['publisher'], 'genre': f['genre'], **nums}

    if f['title']:
        where.append('i.title LIKE :title_like')
        params['title_like'] = f"%{f['title']}%"
    if f['genre']:
        where.append('EXISTS (SELECT 1 FROM game_genre gg WHERE gg.game_id = i.game_id AND gg.genre = :genre)')
    if nums['year_from'] is not None:
        where.append('i.release_year >= :year_from')
    if nums['year_to'] is not None:
        where.append('i.release_year <= :year_to')

    if f['publisher'] and f['subs']:
        where.append('''g.publisher_id IN (
            WITH RECURSIVE family(company_id) AS (
                SELECT company_id FROM company WHERE LOWER(name) = LOWER(:publisher)
                UNION
                SELECT a.subsidiary_id FROM acquires a JOIN family f ON a.parent_id = f.company_id
            )
            SELECT company_id FROM family)''')
    elif f['publisher']:
        where.append('LOWER(i.publisher) = LOWER(:publisher)')

    if f['platforms'] or nums['ram'] is not None or nums['disk'] is not None:
        cond = ['a.game_id = i.game_id']
        if f['platforms']:
            names = [f'p{i}' for i in range(len(f['platforms']))]
            params.update(zip(names, f['platforms']))
            cond.append(f"a.platform_name IN ({', '.join(':' + n for n in names)})")
        if nums['ram'] is not None:
            cond.append('a.min_ram <= :ram')
        if nums['disk'] is not None:
            cond.append('a.disk_space <= :disk')
        where.append(f"EXISTS (SELECT 1 FROM available_on a WHERE {' AND '.join(cond)})")

    if f['stars'] in ('1', '2', '3', '4'):
        where.append('i.avg_rating >= :min_avg')
        params['min_avg'] = int(f['stars']) * 2
    if nums['min_ratings'] is not None:
        where.append('i.num_ratings >= :min_ratings')
    if nums['max_price'] is not None:
        where.append('i.price <= :max_price')
    if f['hide_owned']:
        where.append('i.game_id NOT IN (SELECT game_id FROM owns WHERE player_id = :player_id)')

    sort = a.get('sort') if a.get('sort') in SORT_COLUMNS else 'title'
    direction = 'desc' if a.get('dir') == 'desc' else 'asc'
    per_page = a.get('per_page', 25, type=int)
    if per_page not in PAGE_SIZES:
        per_page = 25

    from_where = f"FROM game_info i JOIN game g ON g.game_id = i.game_id WHERE {' AND '.join(where)}"
    total = query_one(f'SELECT COUNT(*) AS n {from_where}', params)['n']
    pages = max((total + per_page - 1) // per_page, 1)
    page = min(max(a.get('page', 1, type=int), 1), pages)
    rows = query(f'''
        SELECT i.* {from_where}
        ORDER BY {SORT_COLUMNS[sort]} {direction} NULLS LAST, i.title
        LIMIT {per_page} OFFSET {(page - 1) * per_page}''', params)

    genres = query('SELECT DISTINCT genre FROM game_genre ORDER BY genre')
    all_platforms = query('SELECT name FROM platform ORDER BY name')
    publishers = query('SELECT DISTINCT c.name FROM company c JOIN game g ON g.publisher_id = c.company_id ORDER BY c.name')
    ranges = query_one('''SELECT MIN(release_year) AS min_year, MAX(release_year) AS max_year,
                                 MAX(price) AS max_price FROM game_info''')
    if ranges['max_price'] is not None:
        ranges['max_price'] = math.ceil(ranges['max_price'])
    return render_template('games.html', games=rows, f=f, total=total, page=page, pages=pages,
                           per_page=per_page, page_sizes=PAGE_SIZES, sort=sort, direction=direction,
                           genres=genres, all_platforms=all_platforms, publishers=publishers, ranges=ranges)


@app.get('/game/<int:game_id>')
def game(game_id):
    info = query_one('SELECT * FROM game_info WHERE game_id = ?', [game_id])
    if info is None:
        return render_template('message.html', message='Game not found.'), 404
    params = {'id': game_id, 'player_id': current_player()}
    developers = query('''
        SELECT c.company_id, c.name FROM develops d JOIN company c ON c.company_id = d.company_id
        WHERE d.game_id = :id ORDER BY c.name''', params)
    counts = query_one('''
        SELECT (SELECT COUNT(*) FROM owns WHERE game_id = :id) AS owners,
               (SELECT COUNT(*) FROM wishlist WHERE game_id = :id) AS wishlists''', params)
    platform_rows = query('''
        SELECT platform_name, price, min_ram, min_gpu, disk_space FROM available_on
        WHERE game_id = :id ORDER BY platform_name''', params)
    reviews = query('''
        SELECT r.media_name, m.media_type, r.score, r.review_date, r.url
        FROM reviews r JOIN media m ON m.name = r.media_name
        WHERE r.game_id = :id ORDER BY r.score DESC''', params)
    achievements = query('''
        SELECT a.ach_name, a.description, u.player_id IS NOT NULL AS unlocked, u.unlock_date
        FROM achievement a
        LEFT JOIN unlocks u ON u.player_id = :player_id
             AND u.game_id = a.game_id AND u.ach_name = a.ach_name
        WHERE a.game_id = :id
        ORDER BY unlocked DESC, u.unlock_date DESC NULLS LAST, a.ach_name''', params)
    team = query('''
        SELECT d.dev_id, d.name, w.role FROM works_on w JOIN developer d ON d.dev_id = w.dev_id
        WHERE w.game_id = :id ORDER BY w.role, d.name''', params)
    mine = query_one('SELECT * FROM owns WHERE player_id = :player_id AND game_id = :id', params)
    wished = query_one('SELECT 1 FROM wishlist WHERE player_id = :player_id AND game_id = :id',
                       params) is not None
    return render_template('game.html', g=info, developers=developers, counts=counts,
                           platform_rows=platform_rows, reviews=reviews, achievements=achievements,
                           owned=mine is not None, mine=mine, wished=wished, team=team)



class BadInput(Exception):
    pass


@app.errorhandler(BadInput)
def bad_input(error):
    return render_template('message.html', message=str(error)), 400



def game_or_404(game_id):
    if query_one('SELECT 1 FROM game WHERE game_id = ?', [game_id]) is None:
        raise BadInput('Game not found.')
    return {'player_id': current_player(), 'game_id': game_id}


def back_to(game_id):
    target = request.form.get('next', '')
    return redirect(target if target.startswith('/') else url_for('game', game_id=game_id))


@app.post('/game/<int:game_id>/own')
def add_owned(game_id):
    key = game_or_404(game_id)
    execute(('''INSERT INTO owns (player_id, game_id, purchase_date, price_paid)
                SELECT :player_id, :game_id, date('now', 'localtime'),
                       COALESCE((SELECT MIN(price) FROM available_on WHERE game_id = :game_id), 0)
                WHERE TRUE
                ON CONFLICT (player_id, game_id) DO NOTHING''', key),
            ('DELETE FROM wishlist WHERE player_id = :player_id AND game_id = :game_id', key))
    return back_to(game_id)



@app.post('/game/<int:game_id>/own/delete')
def remove_owned(game_id):
    key = game_or_404(game_id)
    execute(('DELETE FROM owns WHERE player_id = :player_id AND game_id = :game_id', key))
    return back_to(game_id)


@app.post('/game/<int:game_id>/wishlist')
def add_wishlist(game_id):
    key = game_or_404(game_id)
    execute(('''INSERT INTO wishlist (player_id, game_id, added_date)
                SELECT :player_id, :game_id, date('now', 'localtime')
                WHERE NOT EXISTS (SELECT 1 FROM owns WHERE player_id = :player_id AND game_id = :game_id)
                ON CONFLICT (player_id, game_id) DO NOTHING''', key))
    return back_to(game_id)


@app.post('/game/<int:game_id>/wishlist/delete')
def remove_wishlist(game_id):
    key = game_or_404(game_id)
    execute(('DELETE FROM wishlist WHERE player_id = :player_id AND game_id = :game_id', key))
    return back_to(game_id)


@app.post('/game/<int:game_id>/unlock')
def unlock(game_id):
    key = game_or_404(game_id)
    key['ach_name'] = request.form.get('ach_name', '')
    try:
        execute(('''INSERT INTO unlocks (player_id, game_id, ach_name, unlock_date)
                    VALUES (:player_id, :game_id, :ach_name, date('now', 'localtime'))
                    ON CONFLICT DO NOTHING''', key))
    except sqlite3.Error:
        raise BadInput('You can only unlock achievements of games you own.')
    return back_to(game_id)


@app.get('/developer/<int:dev_id>')
def developer(dev_id):
    dev = query_one('SELECT * FROM developer WHERE dev_id = ?', [dev_id])
    if dev is None:
        return render_template('message.html', message='Developer not found.'), 404
    jobs = query('''
        SELECT c.company_id, c.name, e.start_date, e.end_date FROM employment e
        JOIN company c ON c.company_id = e.company_id
        WHERE e.dev_id = ? ORDER BY e.end_date DESC NULLS FIRST, e.start_date DESC''', [dev_id])
    credits = query('''
        SELECT i.game_id, i.title, i.release_year, i.publisher, i.publisher_id, w.role
        FROM works_on w JOIN game_info i ON i.game_id = w.game_id
        WHERE w.dev_id = ? ORDER BY i.release_year DESC NULLS LAST, i.title''', [dev_id])
    return render_template('developer.html', dev=dev, jobs=jobs, credits=credits)


@app.get('/company/<int:company_id>')
def company(company_id):
    co = query_one('SELECT * FROM company WHERE company_id = ?', [company_id])
    if co is None:
        return render_template('message.html', message='Company not found.'), 404
    params = {'id': company_id}
    # Walk acquires upward: this company, its parent, the parent's parent, ...
    # Each company has at most one parent (subsidiary_id is the PK), so this is a single path.
    # depth < 20 stops the recursion if the data ever contains a cycle (A -> B -> A).
    chain = query('''
        WITH RECURSIVE chain(company_id, depth) AS (
            SELECT company_id, 0 FROM company WHERE company_id = :id
            UNION ALL
            SELECT a.parent_id, ch.depth + 1
            FROM acquires a JOIN chain ch ON a.subsidiary_id = ch.company_id
            WHERE ch.depth < 20
        )
        SELECT c.company_id, c.name FROM chain ch JOIN company c ON c.company_id = ch.company_id
        ORDER BY ch.depth''', params)
    parent = query_one('''
        SELECT c.company_id, c.name, a.acquire_date
        FROM acquires a JOIN company c ON c.company_id = a.parent_id
        WHERE a.subsidiary_id = :id''', params)
    subsidiaries = query('''
        SELECT c.company_id, c.name, a.acquire_date
        FROM acquires a JOIN company c ON c.company_id = a.subsidiary_id
        WHERE a.parent_id = :id ORDER BY a.acquire_date NULLS LAST, c.name''', params)
    published = query('''
        SELECT game_id, title, release_year, genres FROM game_info
        WHERE publisher_id = :id ORDER BY release_year DESC NULLS LAST, title''', params)
    developed = query('''
        SELECT i.game_id, i.title, i.release_year, i.genres, i.publisher, i.publisher_id
        FROM develops d JOIN game_info i ON i.game_id = d.game_id
        WHERE d.company_id = :id ORDER BY i.release_year DESC NULLS LAST, i.title''', params)
    employees = query('''
        SELECT dv.dev_id, dv.name, e.start_date, e.end_date
        FROM employment e JOIN developer dv ON dv.dev_id = e.dev_id
        WHERE e.company_id = :id
        ORDER BY e.end_date IS NULL DESC, e.start_date DESC, dv.name''', params)
    return render_template('company.html', co=co, chain=chain, parent=parent, subsidiaries=subsidiaries,
                           published=published, developed=developed, employees=employees)


STATUS_FILTERS = {
    'all': ('All', 'TRUE'),
    'playing': ('Playing', "o.status = 'playing'"),
    'completed': ('Completed', "o.status = 'completed'"),
    'dropped': ('Dropped', "o.status = 'dropped'"),
    'never': ('Never played', 'o.play_hours = 0'),
}


@app.get('/library')
def library():
    tab = 'wishlist' if request.args.get('tab') == 'wishlist' else 'games'
    show = request.args.get('show', 'all')
    if show not in STATUS_FILTERS:
        show = 'all'
    player_id = current_player()
    games = query(f'''
        SELECT i.game_id, i.title, i.genres, o.purchase_date, o.price_paid, o.play_hours, o.status, o.my_rating
        FROM owns o JOIN game_info i ON i.game_id = o.game_id
        WHERE o.player_id = ? AND {STATUS_FILTERS[show][1]}
        ORDER BY o.purchase_date DESC''', [player_id])
    hours = sum(g['play_hours'] or 0 for g in games)
    spent = sum(g['price_paid'] or 0 for g in games)
    counts = query_one('SELECT ' + ', '.join(
        f'COUNT(*) FILTER (WHERE {cond}) AS "{key}"' for key, (_, cond) in STATUS_FILTERS.items()
    ) + ' FROM owns o WHERE o.player_id = ?', [player_id])
    wishlist = query('''
        SELECT i.game_id, i.title, i.genres, i.price, w.added_date
        FROM wishlist w JOIN game_info i ON i.game_id = w.game_id
        WHERE w.player_id = ? ORDER BY w.added_date DESC''', [player_id])
    return render_template('library.html', tab=tab, games=games, show=show, filters=STATUS_FILTERS,
                           counts=counts, hours=hours, spent=spent, wishlist=wishlist)


@app.get('/friends')
def friends():
    player_id = current_player()
    tab = 'friends' if request.args.get('tab') == 'friends' else 'recommended'
    hide_owned = request.args.get('hide_owned') == 'on'
    friend_list = query('''
        SELECT p.player_id, p.name, f.since,
               (SELECT COUNT(*) FROM owns o WHERE o.player_id = p.player_id) AS num_owned_games
        FROM friend f JOIN player p ON p.player_id = f.friend_id
        WHERE f.user_id = ? ORDER BY p.name''', [player_id])
    popular = query('''
        SELECT i.game_id, i.title, COUNT(*) AS friends_own,
               json_group_array(json_object('id', p.player_id, 'name', p.name) ORDER BY p.name) AS owners
        FROM friend f
        JOIN player p ON p.player_id = f.friend_id
        JOIN owns o ON o.player_id = f.friend_id
        JOIN game_info i ON i.game_id = o.game_id
        WHERE f.user_id = :id
          AND o.game_id NOT IN (SELECT game_id FROM owns WHERE player_id = :id)
        GROUP BY i.game_id, i.title
        ORDER BY friends_own DESC, i.title
        LIMIT 10''', {'id': player_id})
    for g in popular:
        g['owners'] = json.loads(g['owners'])

    friend_id = request.args.get('friend', type=int)
    friend = next((p for p in friend_list if p['player_id'] == friend_id),
                  friend_list[0] if friend_list else None)
    friend_games = []
    if friend:
        friend_games = query('''
            SELECT i.game_id, i.title, i.genres, i.price, o.play_hours, o.my_rating,
                   mine.game_id IS NOT NULL AS owned
            FROM owns o
            JOIN game_info i ON i.game_id = o.game_id
            LEFT JOIN owns mine ON mine.game_id = o.game_id AND mine.player_id = :me
            WHERE o.player_id = :friend
            ORDER BY o.play_hours DESC NULLS LAST, i.title''',
            {'me': player_id, 'friend': friend['player_id']})
    if hide_owned:
        friend_games = [g for g in friend_games if not g['owned']]
    return render_template('friends.html', tab=tab, friend_list=friend_list, popular=popular,
                           friend=friend, friend_games=friend_games,
                           hide_owned=hide_owned)


@app.post('/friends/add')
def add_friend():
    """Add a friend by player ID. Both directions are written in one transaction (schema 2.1)."""
    me = current_player()
    try:
        other = int(request.form.get('friend_id', '').strip())
    except ValueError:
        raise BadInput('Please enter a player ID (a number).')
    key = {'a': me, 'b': other}
    if query_one('SELECT 1 FROM friend WHERE user_id = :a AND friend_id = :b', key):
        raise BadInput('You are already friends with this player.')
    try:
        execute(("INSERT INTO friend (user_id, friend_id, since) VALUES (:a, :b, date('now', 'localtime'))", key),
                ("INSERT INTO friend (user_id, friend_id, since) VALUES (:b, :a, date('now', 'localtime'))", key))
    except sqlite3.IntegrityError as e:
        if e.sqlite_errorname == 'SQLITE_CONSTRAINT_CHECK':
            raise BadInput("You can't add yourself as a friend.")
        if e.sqlite_errorname == 'SQLITE_CONSTRAINT_FOREIGNKEY':
            raise BadInput(f'No player with ID {other}.')
        raise BadInput('You are already friends with this player.')
    return redirect(url_for('friends', tab='friends', friend=other))


@app.post('/friends/<int:friend_id>/delete')
def remove_friend(friend_id):
    """Remove a friendship: both rows are deleted in one transaction."""
    key = {'a': current_player(), 'b': friend_id}
    execute(('''DELETE FROM friend WHERE (user_id = :a AND friend_id = :b)
                                  OR (user_id = :b AND friend_id = :a)''', key))
    return redirect(url_for('friends', tab='friends'))


if __name__ == '__main__':
    app.run(port=5050, debug=True)
