"""Proposed run-scoped SQLite schema; not yet connected to the crawler."""
import sqlite3


def initialize(connection: sqlite3.Connection) -> None:
    """Create the new schema on a fresh database and enable foreign keys."""
    connection.execute('PRAGMA foreign_keys=ON')
    if connection.execute('PRAGMA foreign_keys').fetchone()[0] != 1:
        raise RuntimeError('Foreign key enforcement could not be enabled')
    connection.executescript('''
        CREATE TABLE IF NOT EXISTS runs (
            run_id TEXT PRIMARY KEY NOT NULL,
            scheduled_at TEXT, schedule_timezone TEXT,
            started_at TEXT NOT NULL, closed_at TEXT,
            status TEXT NOT NULL CHECK(status IN ('open','closed'))
        );
        CREATE TABLE IF NOT EXISTS run_stores (
            run_id TEXT NOT NULL REFERENCES runs(run_id), store_id TEXT NOT NULL,
            name TEXT NOT NULL, city TEXT NOT NULL, latitude REAL, longitude REAL,
            PRIMARY KEY(run_id, store_id)
        );
        CREATE TABLE IF NOT EXISTS run_keywords (
            run_id TEXT NOT NULL REFERENCES runs(run_id), keyword TEXT NOT NULL,
            monthly_searches INTEGER NOT NULL CHECK(monthly_searches >= 0),
            PRIMARY KEY(run_id, keyword)
        );
        CREATE TABLE IF NOT EXISTS searches (
            search_id INTEGER PRIMARY KEY, run_id TEXT NOT NULL,
            store_id TEXT NOT NULL, keyword TEXT NOT NULL, requested_day TEXT NOT NULL,
            UNIQUE(run_id,store_id,keyword,requested_day),
            FOREIGN KEY(run_id,store_id) REFERENCES run_stores(run_id,store_id),
            FOREIGN KEY(run_id,keyword) REFERENCES run_keywords(run_id,keyword)
        );
        CREATE TABLE IF NOT EXISTS pages (
            page_id INTEGER PRIMARY KEY, search_id INTEGER NOT NULL REFERENCES searches(search_id),
            source_page_number INTEGER NOT NULL CHECK(source_page_number >= 0),
            status TEXT NOT NULL CHECK(status IN ('pending','failed','accepted')),
            selected_attempt_id INTEGER, selection_rule TEXT, selected_at TEXT,
            last_error TEXT, updated_at TEXT,
            UNIQUE(search_id,source_page_number),
            FOREIGN KEY(page_id,selected_attempt_id) REFERENCES page_attempts(page_id,attempt_id)
        );
        CREATE TABLE IF NOT EXISTS page_attempts (
            attempt_id INTEGER PRIMARY KEY, page_id INTEGER NOT NULL REFERENCES pages(page_id),
            request_started_at TEXT NOT NULL, fetched_at TEXT, persisted_at TEXT,
            outcome TEXT NOT NULL, http_status INTEGER, validation_status TEXT,
            validation_error TEXT, raw_response TEXT, total INTEGER, has_next INTEGER,
            UNIQUE(page_id,attempt_id)
        );
        CREATE TABLE IF NOT EXISTS listings (
            attempt_id INTEGER NOT NULL REFERENCES page_attempts(attempt_id),
            item_ordinal INTEGER NOT NULL CHECK(item_ordinal > 0), source_position INTEGER,
            normalized_rank INTEGER CHECK(normalized_rank IS NULL OR normalized_rank > 0),
            product_id TEXT NOT NULL, title TEXT, brand TEXT, price REAL, mrp REAL,
            in_stock INTEGER CHECK(in_stock IS NULL OR in_stock IN (0,1)),
            sponsored INTEGER CHECK(sponsored IS NULL OR sponsored IN (0,1)),
            PRIMARY KEY(attempt_id,item_ordinal)
        );
        CREATE TRIGGER IF NOT EXISTS valid_selection_update
        BEFORE UPDATE OF selected_attempt_id ON pages
        WHEN NEW.selected_attempt_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM page_attempts
            WHERE page_id=NEW.page_id AND attempt_id=NEW.selected_attempt_id
              AND validation_status='valid'
        )
        BEGIN SELECT RAISE(ABORT,'selected attempt must be valid and belong to page'); END;
        CREATE TRIGGER IF NOT EXISTS valid_selection_insert
        BEFORE INSERT ON pages
        WHEN NEW.selected_attempt_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM page_attempts
            WHERE page_id=NEW.page_id AND attempt_id=NEW.selected_attempt_id
              AND validation_status='valid'
        )
        BEGIN SELECT RAISE(ABORT,'selected attempt must be valid and belong to page'); END;
    ''')
