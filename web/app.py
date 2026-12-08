from flask import Flask, redirect, render_template, request, session, url_for
from markupsafe import Markup
from psycopg.rows import dict_row
import psycopg

app = Flask(__name__)
app.secret_key = 'gamedb-final-project'

DB = 'dbname=gamedb'


def query(sql, params=None):
    with psycopg.connect(DB, row_factory=dict_row) as conn:
        return conn.execute(sql, params).fetchall()


def query_one(sql, params=None):
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(*statements):
    """Run (sql, params) pairs in one transaction."""
    with psycopg.connect(DB) as conn:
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
    players = query('SELECT player_id, name FROM player ORDER BY name')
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
         ('title', 'genre', 'year_from', 'year_to', 'publisher', 'ram', 'stars', 'min_ratings', 'max_price')}
    f['platforms'] = [p for p in a.getlist('platform') if p]
    f['subs'] = a.get('subs') == 'on'
    f['hide_owned'] = a.get('hide_owned') == 'on'
    nums = {key: to_number(f[key]) for key in ('year_from', 'year_to', 'ram', 'min_ratings', 'max_price')}

    where = ['TRUE']
    params = {'player_id': current_player(), **f, **nums}

    if f['title']:
        where.append('i.title ILIKE %(title_like)s')
        params['title_like'] = f"%{f['title']}%"
    if f['genre']:
        where.append('EXISTS (SELECT 1 FROM game_genre gg WHERE gg.game_id = i.game_id AND gg.genre = %(genre)s)')
    if nums['year_from'] is not None:
        where.append('i.release_year >= %(year_from)s')
    if nums['year_to'] is not None:
        where.append('i.release_year <= %(year_to)s')

    if f['publisher'] and f['subs']:
        where.append('''g.publisher_id IN (
            WITH RECURSIVE family(company_id) AS (
                SELECT company_id FROM company WHERE LOWER(name) = LOWER(%(publisher)s)
                UNION
                SELECT a.subsidiary_id FROM acquires a JOIN family f ON a.parent_id = f.company_id
            )
            SELECT company_id FROM family)''')
    elif f['publisher']:
        where.append('LOWER(i.publisher) = LOWER(%(publisher)s)')

    if f['platforms'] or nums['ram'] is not None:
        cond = ['a.game_id = i.game_id']
        if f['platforms']:
            cond.append('a.platform_name = ANY(%(platforms)s)')
        if nums['ram'] is not None:
            cond.append('a.min_ram <= %(ram)s')
        where.append(f"EXISTS (SELECT 1 FROM available_on a WHERE {' AND '.join(cond)})")

    if f['stars'] in ('1', '2', '3', '4'):
        where.append('i.avg_rating >= %(min_avg)s')
        params['min_avg'] = int(f['stars']) * 2
    if nums['min_ratings'] is not None:
        where.append('i.num_ratings >= %(min_ratings)s')
    if nums['max_price'] is not None:
        where.append('i.price <= %(max_price)s')
    if f['hide_owned']:
        where.append('i.game_id NOT IN (SELECT game_id FROM owns WHERE player_id = %(player_id)s)')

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
                                 CEIL(MAX(price))::INTEGER AS max_price FROM game_info''')
    return render_template('games.html', games=rows, f=f, total=total, page=page, pages=pages,
                           per_page=per_page, page_sizes=PAGE_SIZES, sort=sort, direction=direction,
                           genres=genres, all_platforms=all_platforms, publishers=publishers, ranges=ranges)


@app.get('/game/<int:game_id>')
def game(game_id):
    info = query_one('SELECT * FROM game_info WHERE game_id = %s', [game_id])
    if info is None:
        return render_template('message.html', message='Game not found.'), 404
    params = {'id': game_id, 'player_id': current_player()}
    developers = query('''
        SELECT c.name FROM develops d JOIN company c ON c.company_id = d.company_id
        WHERE d.game_id = %(id)s ORDER BY c.name''', params)
    counts = query_one('''
        SELECT (SELECT COUNT(*) FROM owns WHERE game_id = %(id)s) AS owners,
               (SELECT COUNT(*) FROM wishlist WHERE game_id = %(id)s) AS wishlists''', params)
    platform_rows = query('''
        SELECT platform_name, price, min_ram, min_gpu, disk_space FROM available_on
        WHERE game_id = %(id)s ORDER BY platform_name''', params)
    reviews = query('''
        SELECT r.media_name, m.media_type, r.score, r.review_date, r.url
        FROM reviews r JOIN media m ON m.name = r.media_name
        WHERE r.game_id = %(id)s ORDER BY r.score DESC''', params)
    achievements = query('''
        SELECT a.ach_name, a.description, u.player_id IS NOT NULL AS unlocked, u.unlock_date
        FROM achievement a
        LEFT JOIN unlocks u ON u.player_id = %(player_id)s
             AND u.game_id = a.game_id AND u.ach_name = a.ach_name
        WHERE a.game_id = %(id)s
        ORDER BY unlocked DESC, u.unlock_date DESC NULLS LAST, a.ach_name''', params)
    team = query('''
        SELECT d.dev_id, d.name, w.role FROM works_on w JOIN developer d ON d.dev_id = w.dev_id
        WHERE w.game_id = %(id)s ORDER BY w.role, d.name''', params)
    mine = query_one('SELECT * FROM owns WHERE player_id = %(player_id)s AND game_id = %(id)s', params)
    wished = query_one('SELECT 1 FROM wishlist WHERE player_id = %(player_id)s AND game_id = %(id)s',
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
    if query_one('SELECT 1 FROM game WHERE game_id = %s', [game_id]) is None:
        raise BadInput('Game not found.')
    return {'player_id': current_player(), 'game_id': game_id}


def back_to(game_id):
    target = request.form.get('next', '')
    return redirect(target if target.startswith('/') else url_for('game', game_id=game_id))


@app.post('/game/<int:game_id>/own')
def add_owned(game_id):
    key = game_or_404(game_id)
    execute(('''INSERT INTO owns (player_id, game_id, purchase_date, price_paid)
                SELECT %(player_id)s, %(game_id)s, CURRENT_DATE,
                       COALESCE((SELECT MIN(price) FROM available_on WHERE game_id = %(game_id)s), 0)
                ON CONFLICT (player_id, game_id) DO NOTHING''', key),
            ('DELETE FROM wishlist WHERE player_id = %(player_id)s AND game_id = %(game_id)s', key))
    return back_to(game_id)



@app.post('/game/<int:game_id>/own/delete')
def remove_owned(game_id):
    key = game_or_404(game_id)
    execute(('DELETE FROM owns WHERE player_id = %(player_id)s AND game_id = %(game_id)s', key))
    return back_to(game_id)


@app.post('/game/<int:game_id>/wishlist')
def add_wishlist(game_id):
    key = game_or_404(game_id)
    execute(('''INSERT INTO wishlist (player_id, game_id, added_date)
                SELECT %(player_id)s, %(game_id)s, CURRENT_DATE
                WHERE NOT EXISTS (SELECT 1 FROM owns WHERE player_id = %(player_id)s AND game_id = %(game_id)s)
                ON CONFLICT (player_id, game_id) DO NOTHING''', key))
    return back_to(game_id)


@app.post('/game/<int:game_id>/wishlist/delete')
def remove_wishlist(game_id):
    key = game_or_404(game_id)
    execute(('DELETE FROM wishlist WHERE player_id = %(player_id)s AND game_id = %(game_id)s', key))
    return back_to(game_id)


@app.post('/game/<int:game_id>/unlock')
def unlock(game_id):
    key = game_or_404(game_id)
    key['ach_name'] = request.form.get('ach_name', '')
    try:
        execute(('''INSERT INTO unlocks (player_id, game_id, ach_name, unlock_date)
                    VALUES (%(player_id)s, %(game_id)s, %(ach_name)s, CURRENT_DATE)
                    ON CONFLICT DO NOTHING''', key))
    except psycopg.errors.Error:
        raise BadInput('You can only unlock achievements of games you own.')
    return back_to(game_id)


@app.get('/developer/<int:dev_id>')
def developer(dev_id):
    dev = query_one('SELECT * FROM developer WHERE dev_id = %s', [dev_id])
    if dev is None:
        return render_template('message.html', message='Developer not found.'), 404
    jobs = query('''
        SELECT c.name, e.start_date, e.end_date FROM employment e
        JOIN company c ON c.company_id = e.company_id
        WHERE e.dev_id = %s ORDER BY e.end_date DESC NULLS FIRST, e.start_date DESC''', [dev_id])
    credits = query('''
        SELECT i.game_id, i.title, i.release_year, i.publisher, w.role
        FROM works_on w JOIN game_info i ON i.game_id = w.game_id
        WHERE w.dev_id = %s ORDER BY i.release_year DESC NULLS LAST, i.title''', [dev_id])
    return render_template('developer.html', dev=dev, jobs=jobs, credits=credits)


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
        WHERE o.player_id = %s AND {STATUS_FILTERS[show][1]}
        ORDER BY o.purchase_date DESC''', [player_id])
    hours = sum(g['play_hours'] or 0 for g in games)
    spent = sum(g['price_paid'] or 0 for g in games)
    counts = query_one('SELECT ' + ', '.join(
        f'COUNT(*) FILTER (WHERE {cond}) AS {key}' for key, (_, cond) in STATUS_FILTERS.items()
    ) + ' FROM owns o WHERE o.player_id = %s', [player_id])
    wishlist = query('''
        SELECT i.game_id, i.title, i.genres, i.price, w.added_date
        FROM wishlist w JOIN game_info i ON i.game_id = w.game_id
        WHERE w.player_id = %s ORDER BY w.added_date DESC''', [player_id])
    return render_template('library.html', tab=tab, games=games, show=show, filters=STATUS_FILTERS,
                           counts=counts, hours=hours, spent=spent, wishlist=wishlist)


@app.get('/friends')
def friends():
    player_id = current_player()
    tab = 'friends' if request.args.get('tab') == 'friends' else 'recommended'
    hide_owned = request.args.get('hide_owned') == 'on'
    friend_list = query('''
        SELECT p.player_id, p.name,
               (SELECT COUNT(*) FROM owns o WHERE o.player_id = p.player_id) AS num_owned_games
        FROM friend f JOIN player p ON p.player_id = f.friend_id
        WHERE f.user_id = %s ORDER BY p.name''', [player_id])
    popular = query('''
        SELECT i.game_id, i.title, COUNT(*) AS friends_own,
               json_agg(json_build_object('id', p.player_id, 'name', p.name) ORDER BY p.name) AS owners
        FROM friend f
        JOIN player p ON p.player_id = f.friend_id
        JOIN owns o ON o.player_id = f.friend_id
        JOIN game_info i ON i.game_id = o.game_id
        WHERE f.user_id = %(id)s
          AND o.game_id NOT IN (SELECT game_id FROM owns WHERE player_id = %(id)s)
        GROUP BY i.game_id, i.title
        ORDER BY friends_own DESC, i.title
        LIMIT 10''', {'id': player_id})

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
            LEFT JOIN owns mine ON mine.game_id = o.game_id AND mine.player_id = %(me)s
            WHERE o.player_id = %(friend)s
            ORDER BY o.play_hours DESC NULLS LAST, i.title''',
            {'me': player_id, 'friend': friend['player_id']})
    if hide_owned:
        friend_games = [g for g in friend_games if not g['owned']]
    return render_template('friends.html', tab=tab, friend_list=friend_list, popular=popular,
                           friend=friend, friend_games=friend_games,
                           hide_owned=hide_owned)


if __name__ == '__main__':
    app.run(port=5050, debug=True)
