from flask import Flask, render_template, request, redirect, url_for, jsonify, session, flash
from flask_caching import Cache
import sqlite3
from database import init_db
from functools import wraps
import os
import time

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'zhelezno_dev_key_2024')

# Настройки сессии
app.config['SESSION_PERMANENT'] = False
app.config['SESSION_TYPE'] = 'filesystem'
app.config['SESSION_COOKIE_SECURE'] = False
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

# Настройка кеширования
app.config['CACHE_TYPE'] = 'SimpleCache'
app.config['CACHE_DEFAULT_TIMEOUT'] = 300
cache = Cache(app)

DB_NAME = "event.db"
CACHE_TIMEOUT = 10

# Конфигурация администратора
ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "zhelezno2024"

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get('admin_logged_in'):
            flash("Необходима авторизация администратора", "error")
            return redirect(url_for('admin_login'))
        return f(*args, **kwargs)
    return decorated_function

def station_operator_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get('operator_logged_in'):
            flash("Необходима авторизация оператора", "error")
            return redirect(url_for('operator_login'))
        return f(*args, **kwargs)
    return decorated_function

def get_db():
    return sqlite3.connect(DB_NAME, timeout=30)

def invalidate_cache():
    cache.delete('all_teams_scores')
    cache.delete('api_stations')
    print("🗑️ Кеш сброшен")

def recalc_time_station_points(station_id):
    """
    Пересчитывает баллы для временной станции на основе времени
    Чем меньше время, тем больше баллов (15,14,13...)
    При одинаковом времени команды получают одинаковые баллы
    """
    conn = get_db()
    cursor = conn.cursor()
    
    # Получаем все результаты для этой станции, где есть время
    cursor.execute("""
        SELECT id, team_id, time FROM scores 
        WHERE station_id = ? AND time IS NOT NULL AND time != ''
    """, (station_id,))
    
    results = cursor.fetchall()
    
    if not results:
        conn.close()
        return
    
    # Функция для конвертации времени в секунды
    def time_to_seconds(time_str):
        try:
            if ':' in time_str:
                parts = time_str.split(':')
                minutes = int(parts[0])
                seconds = int(parts[1])
                return minutes * 60 + seconds
            return int(time_str)
        except:
            return 999999  # большое число для ошибочных значений
    
    # Сортируем результаты по времени
    results.sort(key=lambda x: time_to_seconds(x[2]))
    
    # Группируем по времени (в секундах для точности)
    time_groups = {}
    for score_id, team_id, time_str in results:
        seconds = time_to_seconds(time_str)
        if seconds not in time_groups:
            time_groups[seconds] = []
        time_groups[seconds].append(score_id)
    
    # Рассчитываем баллы для каждой группы
    current_position = 1
    for seconds in sorted(time_groups.keys()):
        group_size = len(time_groups[seconds])
        
        # Рассчитываем сумму баллов для группы
        points_sum = 0
        for pos in range(current_position, current_position + group_size):
            points_sum += (16 - pos)  # 15,14,13,... до 1
        
        # Средние баллы для группы
        avg_points = points_sum // group_size
        
        # Обновляем баллы для всех в группе
        for score_id in time_groups[seconds]:
            cursor.execute("""
                UPDATE scores SET points = ? WHERE id = ?
            """, (avg_points, score_id))
        
        current_position += group_size
    
    conn.commit()
    conn.close()
    
    invalidate_cache()

@cache.cached(timeout=CACHE_TIMEOUT, key_prefix='all_teams_scores')
def get_cached_team_scores():
    return get_team_scores()

def get_team_scores(station_id=None):
    """
    Получить сумму баллов для каждой команды
    Если указана станция, возвращает детальную информацию с временем
    """
    conn = get_db()
    cursor = conn.cursor()
    
    if station_id:
        # Детальная информация для конкретной станции
        query = """
            SELECT teams.id, teams.name, 
                   COALESCE(scores.points, 0) as points,
                   scores.time
            FROM teams
            LEFT JOIN scores ON teams.id = scores.team_id AND scores.station_id = ?
            ORDER BY teams.id
        """
        cursor.execute(query, (station_id,))
        rows = cursor.fetchall()
        
        # Получаем тип станции
        cursor.execute("SELECT type FROM stations WHERE id = ?", (station_id,))
        station_type = cursor.fetchone()
        station_type = station_type[0] if station_type else 'points'
        
        teams = []
        for row in rows:
            team = {
                "id": row[0],
                "name": row[1],
                "points": row[2],
                "time": row[3]
            }
            teams.append(team)
        
        conn.close()
        return {
            "teams": teams,
            "station_type": station_type
        }
    else:
        # Общая сумма баллов для главной страницы
        query = """
            SELECT teams.id, teams.name, COALESCE(SUM(scores.points), 0) as total_points
            FROM teams
            LEFT JOIN scores ON teams.id = scores.team_id
            GROUP BY teams.id
            ORDER BY total_points DESC
        """
        cursor.execute(query)
        rows = cursor.fetchall()
        conn.close()
        return [{"id": r[0], "name": r[1], "points": r[2]} for r in rows]

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/stations")
@cache.cached(timeout=60)
def api_stations():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, name, type FROM stations ORDER BY id")
    stations = cursor.fetchall()
    conn.close()
    return jsonify([{"id": s[0], "name": s[1], "type": s[2]} for s in stations])

@app.route("/api/scores")
def api_scores():
    station_id = request.args.get('station')
    
    if station_id and station_id != 'all':
        data = get_team_scores(int(station_id))
        return jsonify(data)
    else:
        teams = get_cached_team_scores()
        return jsonify(teams)

# ========== АВТОРИЗАЦИЯ ==========

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if session.get('admin_logged_in'):
        return redirect(url_for('admin'))
    
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")
        
        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            session.clear()
            session['admin_logged_in'] = True
            session.permanent = False
            flash("Успешный вход!", "success")
            return redirect(url_for('admin'))
        else:
            flash("Неверное имя пользователя или пароль", "error")
    
    return render_template("admin_login.html")

@app.route("/admin/logout")
def admin_logout():
    session.pop('admin_logged_in', None)
    flash("Вы вышли из системы", "info")
    return redirect(url_for('admin_login'))

@app.route("/operator/login", methods=["GET", "POST"])
def operator_login():
    if session.get('operator_logged_in'):
        return redirect(url_for('operator_panel'))
    
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")
        
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT id, station_id FROM station_operators 
            WHERE username = ? AND password = ?
        """, (username, password))
        
        operator = cursor.fetchone()
        conn.close()
        
        if operator:
            session.clear()
            session['operator_logged_in'] = True
            session['operator_id'] = operator[0]
            session['operator_station_id'] = operator[1]
            session.permanent = False
            flash("Успешный вход!", "success")
            return redirect(url_for('operator_panel'))
        else:
            flash("Неверное имя пользователя или пароль", "error")
    
    return render_template("operator_login.html")

@app.route("/operator/logout")
def operator_logout():
    session.pop('operator_logged_in', None)
    session.pop('operator_id', None)
    session.pop('operator_station_id', None)
    flash("Вы вышли из системы", "info")
    return redirect(url_for('operator_login'))

# ========== АДМИН-ПАНЕЛЬ ==========

@app.route("/admin", methods=["GET", "POST"])
@login_required
def admin():
    conn = get_db()
    cursor = conn.cursor()

    # Добавление команды
    if request.method == "POST" and request.form.get("team_name"):
        team_name = request.form.get("team_name")
        if team_name:
            cursor.execute("INSERT OR IGNORE INTO teams (name) VALUES (?)", (team_name,))
            conn.commit()
            flash(f"Команда {team_name} добавлена", "success")
            invalidate_cache()

    # Получаем команды
    cursor.execute("SELECT id, name FROM teams ORDER BY name")
    teams = cursor.fetchall()

    # Получаем станции
    cursor.execute("SELECT id, name, type FROM stations ORDER BY id")
    stations = cursor.fetchall()

    # Получаем операторов
    cursor.execute("""
        SELECT so.id, so.username, s.name as station_name
        FROM station_operators so
        JOIN stations s ON s.id = so.station_id
        ORDER BY s.id, so.username
    """)
    operators = cursor.fetchall()

    # Получаем все результаты
    cursor.execute("""
        SELECT scores.id, teams.name, stations.name, scores.points, scores.time
        FROM scores
        JOIN teams ON teams.id = scores.team_id
        JOIN stations ON stations.id = scores.station_id
        ORDER BY stations.id, teams.name
    """)
    scores = cursor.fetchall()
    
    # Получаем сумму баллов для каждой команды
    team_totals = get_team_scores()

    conn.close()

    return render_template(
        "admin.html",
        teams=teams,
        stations=stations,
        operators=operators,
        scores=scores,
        team_totals=team_totals
    )

@app.route("/add_operator", methods=["POST"])
@login_required
def add_operator():
    username = request.form.get("username")
    password = request.form.get("password")
    station_id = request.form.get("station_id")
    
    if username and password and station_id:
        conn = get_db()
        cursor = conn.cursor()
        try:
            cursor.execute("""
                INSERT INTO station_operators (username, password, station_id)
                VALUES (?, ?, ?)
            """, (username, password, station_id))
            conn.commit()
            flash(f"Оператор {username} успешно добавлен", "success")
        except sqlite3.IntegrityError:
            flash("Оператор с таким именем уже существует", "error")
        finally:
            conn.close()
    return redirect(url_for("admin"))

@app.route("/delete_operator/<int:operator_id>", methods=["POST"])
@login_required
def delete_operator(operator_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM station_operators WHERE id = ?", (operator_id,))
    conn.commit()
    conn.close()
    flash("Оператор удален", "success")
    return redirect(url_for("admin"))

@app.route("/delete_team/<int:team_id>", methods=["POST"])
@login_required
def delete_team(team_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM scores WHERE team_id = ?", (team_id,))
    cursor.execute("DELETE FROM teams WHERE id = ?", (team_id,))
    conn.commit()
    conn.close()
    invalidate_cache()
    flash("Команда удалена", "success")
    return redirect(url_for("admin"))

# ========== МАССОВОЕ УДАЛЕНИЕ ==========

@app.route("/delete_all_scores", methods=["POST"])
@login_required
def delete_all_scores():
    """Удаление всех баллов"""
    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM scores")
        cursor.execute("DELETE FROM sqlite_sequence WHERE name='scores'")
        conn.commit()
        conn.close()
        invalidate_cache()
        flash("✅ Все баллы успешно удалены", "success")
    except Exception as e:
        flash(f"❌ Ошибка при удалении: {str(e)}", "error")
    return redirect(url_for("admin"))

@app.route("/delete_all_teams", methods=["POST"])
@login_required
def delete_all_teams():
    """Удаление всех команд"""
    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM scores")
        cursor.execute("DELETE FROM teams")
        cursor.execute("DELETE FROM sqlite_sequence WHERE name='teams'")
        cursor.execute("DELETE FROM sqlite_sequence WHERE name='scores'")
        conn.commit()
        conn.close()
        invalidate_cache()
        flash("✅ Все команды удалены", "success")
    except Exception as e:
        flash(f"❌ Ошибка при удалении: {str(e)}", "error")
    return redirect(url_for("admin"))

@app.route("/delete_all_stations", methods=["POST"])
@login_required
def delete_all_stations():
    """Удаление всех станций"""
    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM station_operators")
        cursor.execute("DELETE FROM scores")
        cursor.execute("DELETE FROM stations")
        cursor.execute("DELETE FROM sqlite_sequence WHERE name='stations'")
        cursor.execute("DELETE FROM sqlite_sequence WHERE name='scores'")
        conn.commit()
        conn.close()
        invalidate_cache()
        flash("✅ Все станции удалены", "success")
    except Exception as e:
        flash(f"❌ Ошибка при удалении: {str(e)}", "error")
    return redirect(url_for("admin"))

@app.route("/delete_score/<int:score_id>", methods=["POST"])
@login_required
def delete_score(score_id):
    """Удаление конкретной записи баллов"""
    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM scores WHERE id = ?", (score_id,))
        conn.commit()
        conn.close()
        invalidate_cache()
        flash("✅ Запись удалена", "success")
    except Exception as e:
        flash(f"❌ Ошибка при удалении: {str(e)}", "error")
    return redirect(url_for("admin"))

@app.route("/admin/subtract_score", methods=["POST"])
@login_required
def admin_subtract_score():
    """Вычитание баллов администратором"""
    team_id = request.form.get("team_id")
    station_id = request.form.get("station_id")
    points = request.form.get("points")

    if not team_id or not station_id or not points:
        flash("Ошибка: не выбрана команда или станция", "error")
        return redirect(url_for("admin"))

    try:
        points = int(points)
        team_id = int(team_id)
        station_id = int(station_id)
    except ValueError:
        flash("Ошибка: некорректные данные", "error")
        return redirect(url_for("admin"))

    if points <= 0:
        flash("Количество баллов должно быть положительным числом", "error")
        return redirect(url_for("admin"))

    conn = get_db()
    cursor = conn.cursor()

    # Проверяем, есть ли запись
    cursor.execute("""
        SELECT id, points FROM scores 
        WHERE team_id = ? AND station_id = ?
    """, (team_id, station_id))
    
    existing = cursor.fetchone()
    
    if existing:
        score_id, current_points = existing
        if current_points >= points:
            new_points = current_points - points
            
            if new_points == 0:
                cursor.execute("DELETE FROM scores WHERE id = ?", (score_id,))
                flash(f"Все баллы удалены (было {current_points}, вычтено {points})", "success")
            else:
                cursor.execute("""
                    UPDATE scores 
                    SET points = ? 
                    WHERE id = ?
                """, (new_points, score_id))
                flash(f"Вычтено {points} баллов. Текущий результат: {new_points}", "success")
            
            conn.commit()
            invalidate_cache()
        else:
            flash(f"Ошибка: нельзя вычесть {points} баллов, так как у команды только {current_points} баллов на этой станции", "error")
    else:
        flash(f"Ошибка: у этой команды нет баллов на выбранной станции", "error")

    conn.close()
    return redirect(url_for("admin"))

# ========== ОПЕРАТОРЫ СТАНЦИЙ ==========

@app.route("/operator/panel", methods=["GET", "POST"])
@station_operator_required
def operator_panel():
    """Панель оператора станции"""
    station_id = session.get('operator_station_id')
    
    conn = get_db()
    cursor = conn.cursor()
    
    # Получаем информацию о станции
    cursor.execute("SELECT name, type FROM stations WHERE id = ?", (station_id,))
    station = cursor.fetchone()
    station_name = station[0] if station else "Неизвестная станция"
    station_type = station[1] if station else "points"
    
    # Получаем все команды
    cursor.execute("SELECT id, name FROM teams ORDER BY name")
    teams = cursor.fetchall()
    
    # Получаем текущие результаты для этой станции
    cursor.execute("""
        SELECT scores.id, teams.name, scores.points, scores.time
        FROM scores
        JOIN teams ON teams.id = scores.team_id
        WHERE scores.station_id = ?
        ORDER BY 
            CASE WHEN scores.time IS NULL THEN 1 ELSE 0 END,
            scores.time ASC
    """, (station_id,))
    station_scores = cursor.fetchall()
    
    conn.close()
    
    return render_template(
        "operator_panel.html",
        station_name=station_name,
        station_type=station_type,
        teams=teams,
        scores=station_scores
    )

@app.route("/operator/save_result", methods=["POST"])
@station_operator_required
def operator_save_result():
    """Сохранение результата оператором станции"""
    team_id = request.form.get("team_id")
    station_id = session.get('operator_station_id')
    
    # Получаем тип станции
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT type FROM stations WHERE id = ?", (station_id,))
    station_type = cursor.fetchone()[0]
    
    if station_type == 'points':
        # Станция с баллами
        points = request.form.get("points")
        if not team_id or not points:
            flash("Ошибка: не выбрана команда", "error")
            conn.close()
            return redirect(url_for('operator_panel'))
        
        try:
            points = int(points)
        except ValueError:
            flash("Ошибка: некорректные баллы", "error")
            conn.close()
            return redirect(url_for('operator_panel'))
        
        # Проверяем, есть ли уже запись
        cursor.execute("""
            SELECT points FROM scores 
            WHERE team_id = ? AND station_id = ?
        """, (team_id, station_id))
        
        existing = cursor.fetchone()
        
        if existing:
            new_points = existing[0] + points
            cursor.execute("""
                UPDATE scores 
                SET points = ? 
                WHERE team_id = ? AND station_id = ?
            """, (new_points, team_id, station_id))
            flash(f"Добавлено {points} баллов. Текущий результат: {new_points}", "success")
        else:
            cursor.execute("""
                INSERT INTO scores (team_id, station_id, points, time)
                VALUES (?, ?, ?, NULL)
            """, (team_id, station_id, points))
            flash(f"Добавлено {points} баллов", "success")
        
    else:
        # Станция со временем
        time_value = request.form.get("time")
        if not team_id or not time_value:
            flash("Ошибка: не выбрана команда или не указано время", "error")
            conn.close()
            return redirect(url_for('operator_panel'))
        
        # Проверяем формат времени (минуты:секунды или секунды)
        # Простая валидация, можно усложнить
        if ':' in time_value:
            parts = time_value.split(':')
            if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
                flash("Ошибка: неверный формат времени. Используйте ММ:СС", "error")
                conn.close()
                return redirect(url_for('operator_panel'))
        elif not time_value.isdigit():
            flash("Ошибка: время должно быть числом (секунды) или ММ:СС", "error")
            conn.close()
            return redirect(url_for('operator_panel'))
        
        # Проверяем, есть ли уже запись
        cursor.execute("""
            SELECT id FROM scores 
            WHERE team_id = ? AND station_id = ?
        """, (team_id, station_id))
        
        existing = cursor.fetchone()
        
        if existing:
            # Обновляем время
            cursor.execute("""
                UPDATE scores 
                SET time = ? 
                WHERE team_id = ? AND station_id = ?
            """, (time_value, team_id, station_id))
            flash(f"Время обновлено: {time_value}", "success")
        else:
            # Создаём новую запись (points пока 0)
            cursor.execute("""
                INSERT INTO scores (team_id, station_id, points, time)
                VALUES (?, ?, 0, ?)
            """, (team_id, station_id, time_value))
            flash(f"Время сохранено: {time_value}", "success")
        
        # Пересчитываем баллы для этой станции
        conn.commit()  # сначала сохраняем время
        conn.close()
        
        # Пересчитываем баллы
        recalc_time_station_points(station_id)
        
        # Возвращаемся, чтобы не закрывать соединение дважды
        invalidate_cache()
        return redirect(url_for('operator_panel'))
    
    conn.commit()
    conn.close()
    invalidate_cache()
    return redirect(url_for('operator_panel'))

# ========== АДМИН-ОПЕРАЦИИ С БАЛЛАМИ ==========

@app.route("/admin/save_score", methods=["POST"])
@login_required
def admin_save_score():
    team_id = request.form.get("team_id")
    station_id = request.form.get("station_id")
    points = request.form.get("points")

    if not team_id or not station_id or not points:
        flash("Ошибка: не выбрана команда или станция", "error")
        return redirect(url_for("admin"))

    try:
        points = int(points)
    except ValueError:
        flash("Ошибка: некорректные баллы", "error")
        return redirect(url_for("admin"))

    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT points FROM scores 
        WHERE team_id = ? AND station_id = ?
    """, (team_id, station_id))
    
    existing = cursor.fetchone()
    
    if existing:
        new_points = existing[0] + points
        cursor.execute("""
            UPDATE scores 
            SET points = ? 
            WHERE team_id = ? AND station_id = ?
        """, (new_points, team_id, station_id))
        flash(f"Добавлено {points} баллов к существующим", "success")
    else:
        cursor.execute("""
            INSERT INTO scores (team_id, station_id, points, time)
            VALUES (?, ?, ?, NULL)
        """, (team_id, station_id, points))
        flash(f"Добавлено {points} баллов", "success")

    conn.commit()
    conn.close()
    invalidate_cache()
    return redirect(url_for("admin"))

@app.route("/admin/save_time", methods=["POST"])
@login_required
def admin_save_time():
    team_id = request.form.get("team_id")
    station_id = request.form.get("station_id")
    time_value = request.form.get("time")

    if not team_id or not station_id or not time_value:
        flash("Ошибка: не выбрана команда или не указано время", "error")
        return redirect(url_for("admin"))

    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT id FROM scores 
        WHERE team_id = ? AND station_id = ?
    """, (team_id, station_id))
    
    existing = cursor.fetchone()
    
    if existing:
        cursor.execute("""
            UPDATE scores 
            SET time = ? 
            WHERE team_id = ? AND station_id = ?
        """, (time_value, team_id, station_id))
        flash(f"Время обновлено: {time_value}", "success")
    else:
        cursor.execute("""
            INSERT INTO scores (team_id, station_id, points, time)
            VALUES (?, ?, 0, ?)
        """, (team_id, station_id, time_value))
        flash(f"Время сохранено: {time_value}", "success")

    conn.commit()
    conn.close()
    
    # Пересчитываем баллы для этой станции
    recalc_time_station_points(int(station_id))
    
    return redirect(url_for("admin"))

# Остальные маршруты (delete, subtract и т.д.) остаются без изменений
# ...

if __name__ == "__main__":
    init_db()
    
    # Оптимизация базы данных
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_scores_team ON scores(team_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_scores_station ON scores(station_id)")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        conn.commit()
        conn.close()
        print("✅ База данных оптимизирована")
    except Exception as e:
        print(f"⚠️ Ошибка оптимизации БД: {e}")
    
    app.run(debug=True, host='0.0.0.0', port=5000)