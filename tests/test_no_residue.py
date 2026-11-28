"""規則 S6b（2026-11-28 追加）: 秘密の印を付けて消した値を、保存場所のファイルの byte に残さない。
期待値は仕様（vault `Projects/kohako-hikae/spec.md`）の S6b と「消した値が保存場所のファイルに残らない」の例から。
合成の発言だけを使う。"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
import core  # noqa: E402

CFG = core.Config()
CALLS = {"role": "assistant", "content": "", "tool_calls": [
    {"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": json.dumps({"path": "a.txt"})}}]}
SHORT = {"message_uid": "t1aaaaaaaaaaa", "role": "tool", "content": "受付番号は RX-55731。", "timestamp": 1.0, "tool_call_id": "c1"}
FULL = dict(SHORT, content="受付番号は RX-55731。token は ZZ-9999")
T2 = {"message_uid": "u2aaaaaaaaaaa", "role": "user", "content": "RX-55731 を承認", "timestamp": 2.0}
VALUE, SECRET = b"RX-55731", b"ZZ-9999"


def read(path):
    with open(path, "rb") as f:
        return f.read()


def raw(d):
    """保存場所にあるファイル全部の生の byte。"""
    return {n: read(os.path.join(d, n)) for n in sorted(os.listdir(d))}


def hits(d, needle):
    return {n: b.count(needle) for n, b in raw(d).items() if needle in b}


def open_store(d, timeout=5):
    return core.Store(core.open_db(os.path.join(d, "hikae.db"), timeout=timeout), CFG)


def values(store, conv="s1"):
    return sorted(r.value for r in store.rows(conv) if r.kind == "ID")


class NoResidue(unittest.TestCase):
    def test_value_is_gone_from_the_bytes_right_after_the_mark(self):
        with tempfile.TemporaryDirectory() as d:
            store = open_store(d)
            store.scan("s1", [CALLS, SHORT])
            self.assertEqual(values(store), ["RX-55731"])
            self.assertTrue(hits(d, VALUE))  # 控えているので当たり前
            store.scan("s1", [CALLS, FULL])
            self.assertIn("t1aaaaaaaaaaa", store.marks())
            self.assertEqual(values(store), [])
            # 接続は開いたまま
            self.assertEqual(hits(d, VALUE), {})
            self.assertEqual(hits(d, SECRET), {})
            self.assertEqual([n for n in os.listdir(d) if n.endswith(("-wal", "-shm"))], [])
            self.assertEqual(store.scrub_pending(), 0)
            store.conn.close()
            self.assertEqual(hits(d, VALUE), {})

    def test_connection_settings(self):
        with tempfile.TemporaryDirectory() as d:
            store = open_store(d)
            self.assertEqual(store.conn.execute("PRAGMA journal_mode").fetchone()[0].lower(), "delete")
            self.assertEqual(store.conn.execute("PRAGMA secure_delete").fetchone()[0], 1)
            store.conn.close()
        mem = core.Store(sqlite3.connect(":memory:"), CFG)
        self.assertEqual(mem.conn.execute("PRAGMA secure_delete").fetchone()[0], 1)

    def test_process_stopping_without_closing(self):
        with tempfile.TemporaryDirectory() as d:
            code = textwrap.dedent(f"""
                import os, sys
                sys.path.insert(0, {ROOT!r})
                sys.path.insert(0, {os.path.dirname(os.path.abspath(__file__))!r})
                import test_no_residue as t
                store = t.open_store({d!r})
                store.scan("s1", [t.CALLS, t.SHORT])
                store.scan("s1", [t.CALLS, t.FULL])
                os._exit(0)
            """)
            subprocess.run([sys.executable, "-c", code], check=True)
            self.assertEqual(hits(d, VALUE), {})
            self.assertEqual(hits(d, SECRET), {})
            store = open_store(d)
            self.assertIn("t1aaaaaaaaaaa", store.marks())
            store.conn.close()

    def test_same_value_from_an_unmarked_message_stays(self):
        with tempfile.TemporaryDirectory() as d:
            store = open_store(d)
            store.scan("s1", [CALLS, SHORT, T2])
            store.scan("s1", [CALLS, FULL, T2])
            rows = [r for r in store.rows("s1") if r.value == "RX-55731"]
            self.assertEqual([(r.first_uid, r.last_uid) for r in rows], [("u2aaaaaaaaaaa", "u2aaaaaaaaaaa")])
            self.assertTrue(hits(d, VALUE))
            store.conn.close()

    def test_many_records_and_many_marks(self):
        n_messages, per_message, n_marked = 240, 8, 100  # 1,920 行（会話の上限 2,000 行の内）
        cfg = core.Config(scan_tail=10 ** 6)

        def message(i, secret=False):
            ids = [f"KX-{i:03d}{k}{(i * 7919 + k * 104729) % 100000:05d}" for k in range(per_message)]
            text = "。".join(f"{'あ' * ((i * 13 + k * 29) % 90)}受付番号は {v} です" for k, v in enumerate(ids))
            if secret:
                text += "。token は ZZ-9999"
            return {"message_uid": f"m{i:04d}aaaaaaaa", "role": "user", "content": text, "timestamp": float(i)}, ids

        with tempfile.TemporaryDirectory() as d:
            store = core.Store(core.open_db(os.path.join(d, "hikae.db")), cfg)
            store.conn.execute("PRAGMA synchronous=OFF")  # テストを速くするだけ（結果の byte は同じ）
            plain = [message(i) for i in range(n_messages)]
            for start in range(0, n_messages, 50):
                store.scan("s1", [m for m, _ in plain[start:start + 50]])
            self.assertEqual(len(values(store)), n_messages * per_message)
            marked = [(i * 37) % n_messages for i in range(n_marked)]  # 37 と 240 は互いに素。重ならない
            gone = []
            for start in range(0, n_marked, 10):
                batch = marked[start:start + 10]
                store.scan("s1", [message(i, secret=True)[0] for i in batch])
                for i in batch:
                    gone += plain[i][1]
            self.assertEqual(len(store.marks()), n_marked)
            self.assertEqual(store.scrub_pending(), 0)
            blob = b"".join(raw(d).values())
            self.assertEqual([v for v in gone if v.encode() in blob], [])
            self.assertEqual(blob.count(SECRET), 0)
            kept = [v for i, (_, ids) in enumerate(plain) if i not in set(marked) for v in ids]
            self.assertEqual(values(store), sorted(kept))
            self.assertEqual([v for v in kept if v.encode() not in blob], [])
            store.conn.close()

    def test_scrub_that_cannot_run_is_kept_and_retried(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "hikae.db")
            store = open_store(d, timeout=0.2)
            store.scan("s1", [CALLS, SHORT])
            other = sqlite3.connect(path, isolation_level=None, timeout=0.2)
            seen = []

            def trace(statement):  # 詰め直しが始まる瞬間に、ほかの接続が読み取りのロックを取る
                if statement.strip().upper().startswith("VACUUM") and not seen:
                    seen.append(statement)
                    other.execute("BEGIN")
                    other.execute("SELECT count(*) FROM taint").fetchone()
            store.conn.set_trace_callback(trace)
            try:
                self.assertEqual(store.scan("s1", [CALLS, FULL]), 1)  # 読み取りは成功する
                store.conn.set_trace_callback(None)
                self.assertEqual(len(seen), 1)
                self.assertIn("t1aaaaaaaaaaa", store.marks())
                self.assertEqual(values(store), [])
                self.assertEqual(store.scrub_pending(), 1)  # 記録が残る
            finally:
                other.execute("ROLLBACK")
                other.close()
            store.conn.close()
            again = open_store(d)  # ロックが外れた後、次に開いた時
            self.assertEqual(again.scrub_pending(), 0)
            self.assertIn("t1aaaaaaaaaaa", again.marks())
            self.assertEqual(hits(d, VALUE), {})
            again.conn.close()

    def test_stopping_in_the_middle_of_marking(self):
        with tempfile.TemporaryDirectory() as d:
            store = open_store(d)
            store.scan("s1", [CALLS, SHORT])
            store.conn.close()
            code = textwrap.dedent(f"""
                import os, sys
                sys.path.insert(0, {ROOT!r})
                sys.path.insert(0, {os.path.dirname(os.path.abspath(__file__))!r})
                import core, test_no_residue as t
                store = t.open_store({d!r})
                store.conn.execute("PRAGMA cache_size=1")
                def stop(self, conv):  # 印を付けた後、確定の前に止まる（ページを file へ押し出してから）
                    for i in range(400):
                        self.conn.execute("INSERT INTO obs VALUES(?,?,?,?,?,?,?,?,?,?)",
                                          ("zz", "ID", "", "FILL-%05d" % i, "f%d" % i, 0.0, 0, 0, 0, "x" * 400))
                    os._exit(0)
                core.Store._enforce_caps = stop
                store.scan("s1", [t.CALLS, t.FULL])
            """)
            subprocess.run([sys.executable, "-c", code], check=True)
            self.assertIn("hikae.db-journal", os.listdir(d))
            store = open_store(d)  # 印を付ける前の確定済みの状態に戻る
            self.assertEqual(store.marks(), {})
            self.assertEqual(values(store), ["RX-55731"])
            self.assertNotIn("hikae.db-journal", os.listdir(d))
            self.assertEqual(hits(d, b"FILL-"), {})
            store.scan("s1", [CALLS, FULL])  # もう一度読めば同じ結果
            self.assertIn("t1aaaaaaaaaaa", store.marks())
            self.assertEqual(hits(d, VALUE), {})
            self.assertEqual(hits(d, SECRET), {})
            store.conn.close()

    def test_no_scrub_without_a_new_mark(self):
        with tempfile.TemporaryDirectory() as d:
            store = open_store(d)
            seen = []
            store.conn.set_trace_callback(seen.append)
            store.scan("s1", [CALLS, SHORT, T2])
            store.scan("s1", [CALLS, SHORT, T2])
            self.assertEqual([s for s in seen if s.strip().upper().startswith("VACUUM")], [])
            store.scan("s1", [CALLS, FULL, T2])
            self.assertEqual(len([s for s in seen if s.strip().upper().startswith("VACUUM")]), 1)
            store.scan("s1", [CALLS, FULL, T2])  # すでに付いている印では、もう詰め直さない
            self.assertEqual(len([s for s in seen if s.strip().upper().startswith("VACUUM")]), 1)
            store.conn.close()

    def test_wal_shaped_file_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "hikae.db")
            store = open_store(d)
            store.scan("s1", [CALLS, FULL])
            store.conn.close()
            conn = sqlite3.connect(path)
            self.assertEqual(conn.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
            conn.close()
            before = raw(d)
            for _ in range(2):
                with self.assertRaises(core.ProtectionUnknown):
                    core.open_db(path)
            self.assertEqual(raw(d), before)  # hikae.db は変わらず、hikae.db-wal・hikae.db-shm も作られない

    def test_leftover_wal_next_to_the_file_is_refused(self):
        """F3 の表: 隣に hikae.db-wal がある → 確かめられない。SQLite では開かない（どのファイルも変わらない・増えない）。"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "hikae.db")
            store = open_store(d)
            store.scan("s1", [CALLS, FULL])
            store.conn.close()
            with open(path + "-wal", "wb") as f:
                f.write(b"leftover" * 10)
            before = raw(d)
            for _ in range(2):
                with self.assertRaises(core.ProtectionUnknown):
                    core.open_db(path)
            self.assertEqual(raw(d), before)
        with tempfile.TemporaryDirectory() as d:  # 控えのファイルが無く、hikae.db-wal だけが残っている場所でも作らない
            with open(os.path.join(d, "hikae.db-wal"), "wb") as f:
                f.write(b"leftover" * 10)
            before = raw(d)
            with self.assertRaises(core.ProtectionUnknown):
                core.open_db(os.path.join(d, "hikae.db"))
            self.assertEqual(raw(d), before)

    def test_secure_delete_is_set_first_and_verified(self):
        """S6b: 書く接続は、開いた直後に secure_delete を ON にする。ON にできなければ使わない。"""
        statements = []

        class Recording(sqlite3.Connection):
            def execute(self, sql, *a):
                statements.append(sql)
                return super().execute(sql, *a)

        class CannotSecure(sqlite3.Connection):
            def execute(self, sql, *a):
                if "secure_delete" in sql.lower():
                    sql = "PRAGMA secure_delete=OFF"  # ON にできない SQLite の代わり（0 が返る）
                return super().execute(sql, *a)

        real = sqlite3.connect

        def connect_with(factory):
            def connect(*a, **kw):
                kw.setdefault("factory", factory)
                return real(*a, **kw)
            return connect
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "hikae.db")
            core.sqlite3.connect = connect_with(Recording)
            try:
                conn = core.open_db(path)  # 新しく作る時
                self.assertEqual(statements[0], "PRAGMA secure_delete=ON")
                conn.close()
                del statements[:]
                conn = core.open_db(path)  # すでにある時: 読み取り専用で調べた後、書く接続の最初の文
                writes = [s for s in statements if not s.upper().startswith(("SELECT", "PRAGMA USER_VERSION", "PRAGMA JOURNAL_MODE", "PRAGMA QUICK_CHECK"))]
                self.assertEqual(writes[0], "PRAGMA secure_delete=ON")
                self.assertLess(statements.index("PRAGMA secure_delete=ON"),
                                min([i for i, s in enumerate(statements) if s.upper().startswith(("BEGIN", "CREATE", "INSERT"))] or [10 ** 6]))
                conn.close()
                core.sqlite3.connect = connect_with(CannotSecure)
                before = raw(d)
                with self.assertRaises(core.ProtectionUnknown):
                    core.open_db(path)
                self.assertEqual(raw(d), before)
            finally:
                core.sqlite3.connect = real
        with self.assertRaises(core.ProtectionUnknown):
            core.Store(sqlite3.connect(":memory:", factory=CannotSecure), CFG)
        with tempfile.TemporaryDirectory() as d:  # 何も無い場所: ON にできなければ作らない
            core.sqlite3.connect = connect_with(CannotSecure)
            try:
                with self.assertRaises(core.ProtectionUnknown):
                    core.open_db(os.path.join(d, "hikae.db"))
            finally:
                core.sqlite3.connect = real
            self.assertEqual([n for n in os.listdir(d) if os.path.getsize(os.path.join(d, n))], [])

    def test_two_connections_do_not_lose_the_pending_scrub(self):
        """S6b: 詰め直しの間に別の process が新しい印を付けたら、「詰め直しが要る」は残る（か、その後に詰め直される）。
        接続 A が詰め直しを終えて記録を片付ける直前で止まり、その間に接続 B が開き・新しい印を付け、
        B が記録を読む直前に A の片付けが入る、という順を作る。"""
        import threading
        with tempfile.TemporaryDirectory() as d:
            a = open_store(d)
            m2_short = {"message_uid": "t2aaaaaaaaaaa", "role": "user", "content": "受付番号は QW-90210。", "timestamp": 3.0}
            m2_full = dict(m2_short, content="受付番号は QW-90210。token は ZZ-9999")
            a.scan("s1", [CALLS, SHORT, m2_short])
            paused, go = threading.Event(), threading.Event()
            state = {"vacuumed": False}

            def trace_a(statement):
                head = statement.strip().upper()
                if head.startswith("VACUUM"):
                    state["vacuumed"] = True
                elif state["vacuumed"] and "TODO" in head and head.startswith(("UPDATE", "DELETE")) and not paused.is_set():
                    paused.set()
                    go.wait(20)
            a.conn.set_trace_callback(trace_a)
            thread = threading.Thread(target=lambda: a.scan("s1", [CALLS, FULL]))
            thread.start()
            self.assertTrue(paused.wait(20))
            b = open_store(d)  # 開いた時に、残っている「詰め直しが要る」を片付ける
            seen = {"armed": False, "vacuum_after_mark": 0}

            def trace_b(statement):
                head = statement.strip().upper()
                if seen["armed"] and head.startswith("SELECT") and "TODO" in head and thread.is_alive():
                    go.set()
                    thread.join(20)
                if seen["armed"] and head.startswith("VACUUM"):
                    seen["vacuum_after_mark"] += 1
            b.conn.set_trace_callback(trace_b)
            seen["armed"] = True
            b.scan("s1", [m2_full])  # 新しい印。確定の後、記録を読む直前に A の片付けが入る
            go.set()
            thread.join(20)
            self.assertFalse(thread.is_alive())
            self.assertEqual(sorted(b.marks()), ["t1aaaaaaaaaaa", "t2aaaaaaaaaaa"])
            self.assertTrue(seen["vacuum_after_mark"] >= 1 or b.scrub_pending() == 1)
            a.conn.close()
            b.conn.close()
            again = open_store(d)
            self.assertEqual(again.scrub_pending(), 0)
            self.assertEqual(hits(d, b"QW-90210"), {})
            self.assertEqual(hits(d, VALUE), {})
            again.conn.close()

    def test_file_of_the_previous_version_is_refused(self):
        """S6b: 前の版（版の番号 3。WAL を使い、上書きもしていなかった）のファイルは引き継がない。"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "hikae.db")
            store = open_store(d)
            store.scan("s1", [CALLS, FULL])
            store.conn.close()
            conn = sqlite3.connect(path)
            conn.execute("DROP TABLE todo")
            conn.execute("PRAGMA user_version=3")
            conn.commit()
            conn.close()
            before = read(path)
            with self.assertRaises(core.ProtectionUnknown):
                core.open_db(path)
            self.assertEqual(read(path), before)


if __name__ == "__main__":
    unittest.main()
