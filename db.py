import sqlite3
from pathlib import Path

# Store the SQLite database file right inside our project folder
DB_PATH = Path(__file__).parent / "roster.db"


def get_connection() -> sqlite3.Connection:
    """Open a connection to the SQLite database with foreign keys enabled."""
    conn = sqlite3.connect(DB_PATH)
    # Return rows like dictionaries so we can write row["name"] instead of row[1]
    conn.row_factory = sqlite3.Row
    # SQLite turns foreign key checks off by default; this enforces them
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db() -> None:
    """Create all database tables if they do not already exist."""
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS pods (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE
            );

            CREATE TABLE IF NOT EXISTS employees (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT UNIQUE,
                pod_id INTEGER NOT NULL,
                role TEXT NOT NULL DEFAULT 'Agent' CHECK (role IN ('Agent', 'Pod Lead')),
                -- 0=Mon, 1=Tue, 2=Wed, 3=Thu, 4=Fri, 5=Sat, 6=Sun
                preferred_weekly_off INTEGER NOT NULL DEFAULT 6 CHECK (preferred_weekly_off BETWEEN 0 AND 6),
                max_days_per_week INTEGER NOT NULL DEFAULT 6 CHECK (max_days_per_week BETWEEN 1 AND 7),
                is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
                FOREIGN KEY (pod_id) REFERENCES pods(id) ON DELETE RESTRICT
            );

            CREATE TABLE IF NOT EXISTS brands (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                pod_id INTEGER NOT NULL,
                category TEXT DEFAULT 'D2C',
                FOREIGN KEY (pod_id) REFERENCES pods(id) ON DELETE RESTRICT
            );

            CREATE TABLE IF NOT EXISTS processes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL
            );

            -- Separates a brand/process operating calendar from individual employee schedules
            CREATE TABLE IF NOT EXISTS brand_process_rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                brand_id INTEGER NOT NULL,
                process_id INTEGER NOT NULL,
                calendar_type TEXT NOT NULL CHECK (
                    calendar_type IN ('365_DAYS', 'DAILY_EX_HOLIDAYS', 'SUN_HOLIDAYS_OFF')
                ),
                min_staff_weekday INTEGER NOT NULL DEFAULT 1 CHECK (min_staff_weekday >= 0),
                min_staff_sunday INTEGER NOT NULL DEFAULT 1 CHECK (min_staff_sunday >= 0),
                UNIQUE (brand_id, process_id),
                FOREIGN KEY (brand_id) REFERENCES brands(id) ON DELETE CASCADE,
                FOREIGN KEY (process_id) REFERENCES processes(id) ON DELETE CASCADE
            );

            -- Maps which employee handles which brand + process
            CREATE TABLE IF NOT EXISTS assignments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                employee_id INTEGER NOT NULL,
                brand_id INTEGER NOT NULL,
                process_id INTEGER NOT NULL,
                is_primary INTEGER NOT NULL DEFAULT 1 CHECK (is_primary IN (0, 1)),
                UNIQUE (employee_id, brand_id, process_id),
                FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE,
                FOREIGN KEY (brand_id) REFERENCES brands(id) ON DELETE CASCADE,
                FOREIGN KEY (process_id) REFERENCES processes(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS public_holidays (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                holiday_date TEXT NOT NULL UNIQUE, -- Format: YYYY-MM-DD
                name TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS employee_leaves (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                employee_id INTEGER NOT NULL,
                leave_date TEXT NOT NULL, -- Format: YYYY-MM-DD
                leave_type TEXT NOT NULL CHECK (
                    leave_type IN ('PLANNED_LEAVE', 'COMP_OFF', 'UNAVAILABLE')
                ),
                status TEXT NOT NULL DEFAULT 'APPROVED' CHECK (status IN ('APPROVED', 'PENDING')),
                notes TEXT DEFAULT '',
                UNIQUE (employee_id, leave_date),
                FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS roster_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                roster_date TEXT NOT NULL, -- Format: YYYY-MM-DD
                employee_id INTEGER NOT NULL,
                status TEXT NOT NULL CHECK (
                    status IN (
                        'WORKING',
                        'WEEKLY_OFF',
                        'PUBLIC_HOLIDAY',
                        'PLANNED_LEAVE',
                        'COMP_OFF',
                        'UNAVAILABLE'
                    )
                ),
                is_manual_override INTEGER NOT NULL DEFAULT 0 CHECK (is_manual_override IN (0, 1)),
                notes TEXT DEFAULT '',
                UNIQUE (roster_date, employee_id),
                FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
            );

            -- Allows assigning a temporary backup employee for a single day's coverage gap
            CREATE TABLE IF NOT EXISTS temporary_covers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cover_date TEXT NOT NULL, -- Format: YYYY-MM-DD
                brand_id INTEGER NOT NULL,
                process_id INTEGER NOT NULL,
                employee_id INTEGER NOT NULL,
                notes TEXT DEFAULT '',
                UNIQUE (cover_date, brand_id, process_id, employee_id),
                FOREIGN KEY (brand_id) REFERENCES brands(id) ON DELETE CASCADE,
                FOREIGN KEY (process_id) REFERENCES processes(id) ON DELETE CASCADE,
                FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
            );

            -- Tracks Draft vs. Published approval status for each month (e.g., '2026-12')
            CREATE TABLE IF NOT EXISTS roster_approvals (
                month_key TEXT PRIMARY KEY,
                status TEXT NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'PUBLISHED')),
                updated_by TEXT NOT NULL DEFAULT 'Operations Manager',
                updated_at TEXT NOT NULL
            );

            -- Audit trail & stakeholder notification feed for changes after publishing
            CREATE TABLE IF NOT EXISTS change_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                month_key TEXT NOT NULL,
                created_at TEXT NOT NULL,
                event_type TEXT NOT NULL,
                summary TEXT NOT NULL,
                notify_targets TEXT DEFAULT ''
            );
            """
        )


def query_all(sql: str, params: tuple = ()) -> list[dict]:
    """Run a SELECT query and return all rows as a list of Python dictionaries."""
    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]


def execute_write(sql: str, params: tuple = ()) -> int:
    """Run an INSERT, UPDATE, or DELETE statement and return the last inserted row ID."""
    with get_connection() as conn:
        cursor = conn.execute(sql, params)
        conn.commit()
        return cursor.lastrowid


def reset_database() -> None:
    """Delete the existing database file and recreate empty tables (useful for fresh seeding)."""
    if DB_PATH.exists():
        DB_PATH.unlink()
    init_db()


if __name__ == "__main__":
    init_db()
    tables = query_all(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name;"
    )
    print(f"Database ready at: {DB_PATH}")
    print(f"Total tables: {len(tables)}")