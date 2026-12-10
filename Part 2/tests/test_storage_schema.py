import sqlite3
import unittest

from app import storage


class StorageSchemaTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        storage.initialize(self.db)
        self.db.execute("INSERT INTO runs(run_id, started_at, status) VALUES ('r1','2026-01-01T00:00:00Z','open')")
        self.db.execute("INSERT INTO run_stores VALUES ('r1','s1','Store','City',0,0)")
        self.db.execute("INSERT INTO run_keywords VALUES ('r1','oats',100)")
        self.db.execute("INSERT INTO searches(search_id,run_id,store_id,keyword,requested_day) VALUES (1,'r1','s1','oats','2026-01-01')")
        self.db.execute("INSERT INTO pages(page_id,search_id,source_page_number,status) VALUES (1,1,1,'pending'),(2,1,2,'pending')")

    def tearDown(self):
        self.db.close()

    def test_page_identity_and_zero_based_source(self):
        self.db.execute("INSERT INTO pages(page_id,search_id,source_page_number,status) VALUES (3,1,0,'pending')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO pages(page_id,search_id,source_page_number,status) VALUES (4,1,0,'pending')")

    def test_attempt_positions_are_scoped_to_individual_attempt(self):
        self.db.execute("INSERT INTO page_attempts(attempt_id,page_id,request_started_at,outcome) VALUES (1,1,'t','started'),(2,1,'t','started')")
        self.db.execute("INSERT INTO listings(attempt_id,item_ordinal,source_position,product_id) VALUES (1,1,0,'A'),(2,1,0,'B')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO listings(attempt_id,item_ordinal,source_position,product_id) VALUES (1,1,0,'C')")

    def test_selected_attempt_must_belong_to_page(self):
        self.db.execute("INSERT INTO page_attempts(attempt_id,page_id,request_started_at,outcome,validation_status) VALUES (1,1,'t','response','valid')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE pages SET selected_attempt_id=1 WHERE page_id=2")
        self.db.execute("UPDATE pages SET selected_attempt_id=1 WHERE page_id=1")

    def test_invalid_attempt_cannot_be_selected(self):
        self.db.execute("INSERT INTO page_attempts(attempt_id,page_id,request_started_at,outcome,validation_status) VALUES (1,1,'t','response','invalid')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE pages SET selected_attempt_id=1 WHERE page_id=1")

    def test_foreign_keys_and_non_null_search_scope(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO searches(search_id,run_id,store_id,keyword,requested_day) VALUES (2,'r1','other','oats','2026-01-01')")
