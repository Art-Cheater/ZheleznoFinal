import sqlite3

DB_NAME = "event.db"

def get_connection():
    return sqlite3.connect(DB_NAME)

def init_db():
    conn = get_connection()
    cursor = conn.cursor()

    # Таблица команд
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS teams (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE NOT NULL
    )
    """)

    # Таблица станций с типом (time или points)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS stations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE NOT NULL,
        type TEXT DEFAULT 'points'  -- 'time' или 'points'
    )
    """)

    # Таблица результатов (теперь с полем time)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS scores (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        team_id INTEGER,
        station_id INTEGER,
        points INTEGER DEFAULT 0,
        time TEXT,  -- для временных станций (например "2:15" или "135")
        UNIQUE(team_id, station_id),
        FOREIGN KEY(team_id) REFERENCES teams(id),
        FOREIGN KEY(station_id) REFERENCES stations(id)
    )
    """)
    
    # Таблица операторов
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS station_operators (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        station_id INTEGER NOT NULL,
        FOREIGN KEY(station_id) REFERENCES stations(id)
    )
    """)

    conn.commit()
    
    # Добавляем станции с их типами
    stations_data = [
        (1, 'Биатлон «Железная точность»', 'time'),
        (2, '«Железная скорость»', 'time'),
        (3, 'Керлинг «Железная стратегия»', 'points'),
        (4, 'Санный спорт «Железный вираж»', 'time'),
        (5, 'Дартс', 'points'),
        (6, 'Снежный рафтинг', 'time'),
        (7, 'Эстафета чемпионов', 'time')
    ]
    
    for station_id, name, station_type in stations_data:
        cursor.execute(
            "INSERT OR IGNORE INTO stations (id, name, type) VALUES (?, ?, ?)",
            (station_id, name, station_type)
        )
    
    conn.commit()
    conn.close()
    print("База данных создана/обновлена")

if __name__ == "__main__":
    init_db()