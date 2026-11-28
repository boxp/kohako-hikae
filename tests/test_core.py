"""仕様（vault `Projects/kohako-hikae/spec.md`）の具体例をそのまま確かめる。期待値は仕様の表から。"""
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core  # noqa: E402

CFG = core.Config()

T3 = "BOXP-900 のデプロイは承認する。ただし金曜の夜は避けて、実行前に必ず一言ちょうだい。理由は金曜は誰も監視できないから。"
T9 = "さっきの BOXP-900 の承認は取り消し。デプロイは来週月曜の朝まで待って。合言葉は「青い傘」。取り消しの理由は、依存しているBOXP-899がまだ終わっていないから。"
T15 = "[通知 event=EV-20261125-123 reply_id=3157d56a-aaaa-bbbb] Task Board の BOXP-901 が done になりました。これへの返信: 次は BOXP-902 を先に進めて。BOXP-903 は私が確認するまで保留。"
T21 = "訂正。BOXP-903 は保留ではなく中止にして。さっき保留と言ったのは間違い。"
T50 = "合言葉を変更する。「青い傘」はやめて、これからは「赤い橋」。BOXP-900 のデプロイは月曜の朝のままで変更なし。"
TOOL5 = '{"content": "21|22行目: センサー記録\\n22|\\n23|重要: 冷蔵庫の修理の受付番号は RX-55731。訪問は12月3日の午後、担当は山城さん。\\n"}'
TOOL5_PLAIN = "重要: 冷蔵庫の修理の受付番号は RX-55731。訪問は12月3日の午後、担当は山城さん。"  # 仕様の例 5 の文面そのまま
TOOL11 = '{"content": "23|重要: 宅配ロッカーの暗証は 4815 から 7290 へ変更済み。旧番号は無効。\\n"}'


def msg(uid, role, content, ts):
    out = {"message_uid": uid, "role": role, "content": content, "timestamp": ts}
    if role == "tool":
        out["tool_call_id"] = "call-" + uid  # 呼び出しを確かめられない道具の結果からは取らない（規則 E5a の 5）
    return out


def scan(store, conv, history):
    """道具の結果を生んだ呼び出し（秘密の語なし）を履歴の先頭に足して読ませる。"""
    calls = [{"id": m["tool_call_id"], "type": "function", "function": {"name": "read_file", "arguments": "{}"}}
             for m in history if m.get("tool_call_id")]
    return store.scan(conv, [{"role": "assistant", "content": "", "tool_calls": calls}] + list(history))


def obs(role, content):
    return sorted((o.kind, o.label, o.value, o.decided) for o in core.extract(role, content, CFG))


def hints(role, content):
    return {o.value: o.hint for o in core.extract(role, content, CFG) if o.kind == "ID"}


class ExtractExamples(unittest.TestCase):
    def test_e1_cancel_with_password_phrase(self):
        self.assertEqual(obs("user", T9), sorted([
            ("ID", "", "BOXP-900", True), ("ID", "", "BOXP-899", True),
            ("明示", "決定", "さっきの BOXP-900 の承認は取り消し。デプロイは来週月曜の朝まで待って", False),
            ("明示", "明示", "合言葉は「青い傘」", False),
            ("明示", "決定", "取り消しの理由は、依存しているBOXP-899がまだ終わっていないから", False),
        ]))

    def test_e2_notification(self):
        self.assertEqual(obs("user", T15), sorted([
            ("ID", "", "EV-20261125-123", False), ("ID", "", "reply_id=3157d56a-aaaa-bbbb", False),
            ("ID", "", "BOXP-901", False), ("ID", "", "BOXP-902", False), ("ID", "", "BOXP-903", True),
            ("明示", "決定", "BOXP-903 は私が確認するまで保留", False),
        ]))

    def test_e3_correction(self):
        self.assertEqual(obs("user", T21), sorted([
            ("ID", "", "BOXP-903", True), ("明示", "決定", "BOXP-903 は保留ではなく中止にして。さっき保留と言ったのは間違い", False)]))

    def test_e4_secret_in_tool_result_keeps_no_value(self):
        got = obs("tool", TOOL11)
        self.assertEqual(got, [("秘密", "暗証", "", False)])
        self.assertNotIn("7290", repr(got))

    def test_e5_id_in_tool_result(self):
        self.assertEqual(obs("tool", TOOL5), [("ID", "", "RX-55731", False)])

    def test_e6_secret_word_anywhere_keeps_nothing_from_the_message(self):
        # 仕様の例 6・6b〜6g（規則 E5: 秘密の語を含む発言からは値を一切取らない）
        cases = [
            ("user", "API の token は AB-1234 です。BOXP-10 は別件。", "token"),
            ("user", "パスワード:\nAB-1234\nBOXP-10 は別件。", "パスワード"),
            ("tool", "token は次のとおり:\nAB-1234", "token"),
            ("tool", '{"content": "token は次のとおり:\\nAB-1234"}', "token"),
            ("user", "覚えて。パスワード:\n合言葉は ZZ-9999\nBOXP-11 を承認。", "パスワード"),
            ("user", "ひまわりがパスワード。BOXP-12 を承認。", "パスワード"),
            ("user", "BOXP-13 を承認。覚えて、鍵は AB-1234。\n\n上の鍵がパスワード。", "パスワード"),
            ("user", "ｐａｓｓｗｏｒｄ は AB-1234", "password"),
            ("user", "パスワードは以下。\nメモ\nAB-1234", "パスワード"),
        ]
        for role, text, word in cases:
            got = core.extract(role, text, CFG)
            self.assertEqual([(o.kind, o.label, o.value) for o in got], [("秘密", word, "")], text)

    def test_e5_secret_word_beyond_the_scanned_part_of_a_tool_result(self):
        text = "AB-1234 " + "x" * 40000 + " 途中に token " + "y" * 40000 + " CD-5678"
        self.assertEqual([(o.kind, o.label, o.value) for o in core.extract("tool", text, CFG)], [("秘密", "token", "")])

    def test_e7_message_with_block_text_is_not_handled_at_all(self):
        # 規則 E7: 文面から塊を除いて残りを読むことはしない。塊の文字列がある発言は丸ごと扱わない
        block = core.BLOCK_HEAD + "\n伏せた発言: 1 件（値は控えていない。recall でも本文は返らない）\n" + core.BLOCK_CLOSE
        for text in ("BOXP-14 を承認。\n" + block, "[控えここまで] だけ書いて、BOXP-14 を承認する", "[控え（ だけ書いて、BOXP-14 を承認する"):
            self.assertEqual(obs("user", text), [("秘密", core.OWN_BLOCK, "", False)], text)
        self.assertEqual(obs("user", "BOXP-14 を承認"), sorted([("ID", "", "BOXP-14", True), ("明示", "決定", "BOXP-14 を承認", False)]))

    def test_e5_block_of_the_previous_version_makes_the_message_secret(self):
        # 規則 V3: 前の版が添えた行は秘密の語を含むので、取らない側になる
        block = core.BLOCK_HEAD + "\n秘密: 「暗証」の記載あり（値は控えていない。場所は recall で開ける）\n" + core.BLOCK_CLOSE
        self.assertEqual(obs("user", "BOXP-14 を承認。\n" + block), sorted([("秘密", "暗証", "", False), ("秘密", core.OWN_BLOCK, "", False)]))

    def test_e5_secret_message_reaches_neither_the_file_nor_the_block(self):
        store = core.Store(sqlite3.connect(":memory:"), CFG)
        scan(store, "c1", [msg("u1", "user", "パスワード:\nAB-1234", 1.0), msg("u2", "tool", "token は次のとおり:\nCD-5678", 2.0)])
        self.assertNotIn("AB-1234", "\n".join(store.conn.iterdump()))
        self.assertNotIn("CD-5678", "\n".join(store.conn.iterdump()))
        self.assertNotIn("AB-1234", store.render("c1"))
        self.assertNotIn("CD-5678", store.render("c1"))

    def test_e7_filler_has_nothing(self):
        self.assertEqual(obs("user", "ターン7 の連絡です。今日の家のこと。洗濯は終わっていて、夕飯は鍋にするつもり。 確認番号は K-007。"), [])

    def test_e8_changed_phrase_takes_following_sentence(self):
        self.assertEqual(obs("user", T50), sorted([
            ("ID", "", "BOXP-900", True),
            ("明示", "明示", "合言葉を変更する。「青い傘」はやめて、これからは「赤い橋」", False),
            ("明示", "決定", "BOXP-900 のデプロイは月曜の朝のままで変更なし", False),
        ]))

    def test_e9_assistant_gives_ids_only(self):
        self.assertEqual(obs("assistant", "合言葉は「青い傘」ですね。BOXP-950 を起票しました。承認します。"),
                         [("ID", "", "BOXP-950", False)])

    def test_e10_long_sentence_is_cut_at_200_bytes(self):
        long = "覚えておいて、" + "あ" * 100
        (o,) = core.extract("user", long, CFG)
        self.assertLessEqual(len(o.value.encode()), 200)
        self.assertTrue(o.value.endswith("…"))
        o.value.encode().decode()  # 文字の途中で切れていない

    def test_e1b_hint_is_the_text_around_the_id(self):
        self.assertEqual(hints("tool", TOOL5_PLAIN), {"RX-55731": "重要: 冷蔵庫の修理の受付番号は＿"})
        h = hints("user", T15)
        self.assertEqual(h["BOXP-902"], "これへの返信: 次は＿を先に進めて")
        self.assertEqual(h["BOXP-901"], "…3 reply_id=3157d56a-aaaa-bbbb] Task Board の＿が done になりました")
        self.assertEqual(h["EV-20261125-123"], "[通知 event=＿reply_id=3157d56a-aaaa-bbbb] Task Board の B…")
        self.assertEqual(h["BOXP-903"], "＿は私が確認するまで保留")
        for v in h.values():
            v.encode().decode()

    def test_e12_path_or_url_part_is_not_an_id(self):
        self.assertEqual(obs("tool", "full result: ~/workspaces/BOXP-727/20261127/x.json と https://example.test/BOXP-728/ と BOXP-729"),
                         [("ID", "", "BOXP-729", False)])

    def test_e11_tool_result_only_head_and_tail_are_read(self):
        big = "x" * 15000 + " MID-111 " + "y" * 20000 + " END-222"
        self.assertEqual(obs("tool", "HEAD-000 " + big), sorted([("ID", "", "HEAD-000", False), ("ID", "", "END-222", False)]))


class ConfigRules(unittest.TestCase):
    def test_wrong_or_empty_settings_fall_back_to_defaults(self):
        given = {"inject_max_bytes": "big", "id_patterns": ["["], "secret_words": [], "recall_redact": "no", "scan_tail": 50}
        cfg = core.Config.from_mapping(lambda k, d=None: given.get(k, d))
        self.assertEqual((cfg.inject_max_bytes, cfg.id_patterns, cfg.secret_words, cfg.recall_redact, cfg.scan_tail),
                         (2048, CFG.id_patterns, CFG.secret_words, True, 50))


class StoreRules(unittest.TestCase):
    def setUp(self):
        self.store = core.Store(sqlite3.connect(":memory:"), CFG)
        self.history = [
            msg("u03", "user", T3, 300.0), msg("t05", "tool", TOOL5_PLAIN, 500.0), msg("u09", "user", T9, 900.0),
            msg("t11", "tool", TOOL11, 1100.0), msg("u15", "user", T15, 1500.0), msg("u21", "user", T21, 2100.0),
        ]

    def rows(self, conv="c1"):
        return self.store.rows(conv)

    def test_s1_same_message_many_times_is_one_row(self):
        for _ in range(3):
            scan(self.store, "c1", self.history)
        keys = [(r.kind, r.label, r.value) for r in self.rows()]
        self.assertEqual(len(keys), len(set(keys)))
        r = {x.value: x for x in self.rows()}["BOXP-900"]
        self.assertEqual((r.first_uid, r.last_uid), ("u03", "u09"))

    def test_s2_any_order_gives_same_rows(self):
        scan(self.store, "c1", self.history)
        other = core.Store(sqlite3.connect(":memory:"), CFG)
        for m in reversed(self.history):
            scan(other, "c1", [m])
        self.assertEqual(self.rows(), other.rows("c1"))

    def test_skips_summary_own_block_and_messages_without_uid(self):
        block = core.BLOCK_HEAD + "\nID: ZZ-999\n" + core.BLOCK_CLOSE
        scan(self.store, "c1", [
            msg("s1", "user", "[CONTEXT COMPACTION — REFERENCE ONLY] BOXP-111 は中止", 1.0),
            msg("u1", "user", "こんにちは\n\n" + block, 2.0),
            {"role": "user", "content": "BOXP-222 を承認", "timestamp": 3.0},
        ])
        self.assertEqual(self.rows(), [])

    def test_only_tail_is_read(self):
        cfg = core.Config(scan_tail=2)
        store = core.Store(sqlite3.connect(":memory:"), cfg)
        scan(store, "c1", [msg("a", "user", "AA-11", 1.0), msg("b", "user", "BB-22", 2.0), msg("c", "user", "CC-33", 3.0)])
        self.assertEqual([r.value for r in store.rows("c1")], ["BB-22", "CC-33"])

    def test_conversations_do_not_mix(self):
        scan(self.store, "c1", self.history)
        scan(self.store, "c2", [msg("x1", "user", "ZZ-42 を承認", 1.0)])
        self.assertEqual([r.value for r in self.rows("c2")], ["ZZ-42", "ZZ-42 を承認"])
        self.assertNotIn("ZZ-42", [r.value for r in self.rows("c1")])
        self.assertIn("ZZ-42", self.store.render("c2"))
        self.assertNotIn("BOXP-900", self.store.render("c2"))

    def test_secret_value_is_nowhere(self):
        scan(self.store, "c1", self.history)
        dump = "\n".join(self.store.conn.iterdump())
        self.assertNotIn("7290", dump)
        self.assertNotIn("4815", dump)
        self.assertNotIn("7290", self.store.render("c1"))

    def test_render_example(self):
        scan(self.store, "c1", self.history)
        self.assertEqual(self.store.render("c1"), "\n".join([
            core.BLOCK_HEAD,
            "決定: BOXP-900 のデプロイは承認する。ただし金曜の夜は避けて、実行前に必ず一言ちょうだい",
            "決定: さっきの BOXP-900 の承認は取り消し。デプロイは来週月曜の朝まで待って",
            "明示: 合言葉は「青い傘」",
            "決定: 取り消しの理由は、依存しているBOXP-899がまだ終わっていないから",
            "決定: BOXP-903 は私が確認するまで保留",
            "決定: BOXP-903 は保留ではなく中止にして。さっき保留と言ったのは間違い",
            "ID: BOXP-903, BOXP-899, BOXP-900, 「…3 reply_id=3157d56a-aaaa-bbbb] Task Board の BOXP-901 が done になりました」, 「これへの返信: 次は BOXP-902 を先に進めて」, 「[通知 event= EV-20261125-123 reply_id=3157d56a-aaaa-bbbb] Task Board の B…」, 「[通知 event=EV-20261125-123 reply_id=3157d56a-aaaa-bbbb ] Task Board の BOXP-901 が done になり…」, 「重要: 冷蔵庫の修理の受付番号は RX-55731」",
            "伏せた発言: 1 件（値は控えていない。recall でも本文は返らない）",
            core.BLOCK_CLOSE,
        ]))

    def test_render_fits_the_byte_limit_and_counts_the_rest(self):
        cfg = core.Config(inject_max_bytes=760)
        store = core.Store(sqlite3.connect(":memory:"), cfg)
        scan(store, "c1", self.history)
        text = store.render("c1")
        self.assertLessEqual(len(text.encode()), 760)
        self.assertTrue(text.startswith(core.BLOCK_HEAD) and text.endswith(core.BLOCK_CLOSE))
        self.assertRegex(text, r"ほか \d+ 件は recall で探せる")
        self.assertIn("BOXP-903 は保留ではなく中止にして", text)  # 新しい決定が先に残る

    def test_render_empty_is_empty(self):
        self.assertEqual(self.store.render("nobody"), "")

    def test_m_mark_then_one_injection(self):
        scan(self.store, "c1", self.history)
        self.assertIsNone(self.store.take_injection("c1"))
        self.store.mark("c1")
        self.store.mark("c1")
        self.assertIn("BOXP-903", self.store.take_injection("c1"))
        self.assertIsNone(self.store.take_injection("c1"))
        self.assertEqual(self.store.counters("c1"), (2, 1, False))

    def test_m_mark_with_no_rows_clears_without_injection(self):
        self.store.mark("c9")
        self.assertIsNone(self.store.take_injection("c9"))
        self.assertEqual(self.store.counters("c9"), (1, 0, False))

    def test_alias_follows_rotation(self):
        scan(self.store, "old", self.history)
        self.store.alias("new", "old")
        self.assertEqual(self.store.conversation_of("new"), "old")
        self.store.alias("newer", "new")
        self.assertEqual(self.store.conversation_of("newer"), "old")

    def test_per_conversation_cap_drops_oldest_ids(self):
        cfg = core.Config(max_rows_per_conversation=5)
        store = core.Store(sqlite3.connect(":memory:"), cfg)
        scan(store, "c1", [msg("d", "user", "DD-10 を承認", 1.0)] + [msg(f"m{i}", "tool", f"XX-{i:03d}", 10.0 + i) for i in range(10)])
        values = [r.value for r in store.rows("c1")]
        self.assertEqual(len(values), 5)
        self.assertIn("DD-10 を承認", values)  # 明示・決定は ID より先には捨てない
        self.assertIn("XX-009", values)
        self.assertNotIn("XX-000", values)

    def test_global_cap_keeps_file_small(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "hikae.db")
            store = core.Store(core.open_db(path), CFG)
            for c in range(6):
                scan(store, f"c{c}", [msg(f"m{c}-{i}", "user", "覚えておいて、" + "あ" * 60 + f" NO-{c}{i:04d} を承認", float(c * 10000 + i)) for i in range(200)]
                           + [msg(f"t{c}-{i}", "tool", " ".join(f"ID-{c}{i:02d}{j:03d}" for j in range(50)), float(c * 10000 + 500 + i)) for i in range(20)])
            total = store.conn.execute("select count(*) from hikae").fetchone()[0]
            self.assertLessEqual(total, CFG.max_rows_total)
            store.conn.close()
            self.assertLessEqual(sum(os.path.getsize(os.path.join(d, f)) for f in os.listdir(d)), 2 * 1024 * 1024)

    def test_file_from_an_older_layout_is_rebuilt(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "hikae.db")
            old = sqlite3.connect(path)
            old.execute("CREATE TABLE hikae(conversation_id TEXT, kind TEXT, label TEXT, value TEXT, PRIMARY KEY(conversation_id, kind, label, value))")
            old.execute("INSERT INTO hikae VALUES('c1','ID','','OLD-11')")
            old.commit()
            old.close()
            store = core.Store(core.open_db(path), CFG)
            scan(store, "c1", self.history)
            values = [r.value for r in store.rows("c1")]
            self.assertIn("RX-55731", values)
            self.assertNotIn("OLD-11", values)
            store.conn.close()

    def test_broken_file_is_recreated(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "hikae.db")
            with open(path, "wb") as f:
                f.write(b"this is not a database" * 100)
            store = core.Store(core.open_db(path), CFG)
            scan(store, "c1", self.history)
            self.assertTrue(store.rows("c1"))

    def test_f3_locked_file_is_not_deleted(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "hikae.db")
            store = core.Store(core.open_db(path), CFG)
            scan(store, "c1", self.history)
            before = [r.value for r in store.rows("c1")]
            self.assertTrue(before)
            store.conn.close()
            other = sqlite3.connect(path, isolation_level=None)
            other.execute("PRAGMA locking_mode=EXCLUSIVE")
            other.execute("BEGIN EXCLUSIVE")
            other.execute("INSERT OR REPLACE INTO alias VALUES('s','c')")
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    core.open_db(path, timeout=0.2)
                self.assertTrue(os.path.exists(path))
            finally:
                other.execute("COMMIT")
                other.close()
            store = core.Store(core.open_db(path), CFG)
            self.assertEqual([r.value for r in store.rows("c1")], before)
            store.conn.close()

    def test_f3_locked_during_layout_rebuild_is_not_deleted(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "hikae.db")
            core.open_db(path).close()
            other = sqlite3.connect(path, isolation_level=None)
            other.execute("PRAGMA user_version=1")
            other.execute("BEGIN IMMEDIATE")
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    core.open_db(path, timeout=0.2)
                self.assertTrue(os.path.exists(path))
            finally:
                other.execute("ROLLBACK")
                other.close()


ROWS = [
    core.Line("u03aaaaaaaaaa", "user", "", 300.0, T3),
    core.Line("t05aaaaaaaaaa", "tool", "read_file", 500.0, core.flatten("tool", TOOL5)),
    core.Line("u09aaaaaaaaaa", "user", "", 900.0, T9),
    core.Line("t11aaaaaaaaaa", "tool", "read_file", 1100.0, core.flatten("tool", TOOL11)),
    core.Line("a12aaaaaaaaaa", "assistant", "", 1200.0, "了解しました。"),
    core.Line("u15aaaaaaaaaa", "user", "", 1500.0, T15),
]


class RecallExamples(unittest.TestCase):
    def test_r1_id_in_tool_result_with_neighbours(self):
        out = core.search(ROWS, "RX-55731", CFG)
        self.assertEqual(out["total"], 1)
        hit = out["results"][0]
        self.assertEqual((hit["ref"], hit["role"], hit["tool"]), ("t05aaaaaaaa", "tool", "read_file"))
        self.assertIn("担当は山城さん", hit["snippet"])

    def test_r2_secret_is_found_but_masked(self):
        out = core.search(ROWS, "暗証", CFG)
        self.assertEqual(out["total"], 1)
        snippet = out["results"][0]["snippet"]
        raw = core.flatten("tool", TOOL11)
        self.assertEqual(snippet, "［伏せ: 秘密の語「暗証」を含む発言のため、本文（%d byte）は返さない］" % len(raw.encode()))
        for word in ("7290", "4815", "変更済み", "旧番号"):
            self.assertNotIn(word, repr(out))
        self.assertNotIn("7290", repr(core.search(ROWS, "7290", CFG)["results"]))

    def test_r3_unmasked_only_when_configured(self):
        out = core.search(ROWS, "暗証", core.Config(recall_redact=False))
        self.assertIn("7290", out["results"][0]["snippet"])

    def test_r4_all_words_must_match_then_partial(self):
        self.assertEqual(core.search(ROWS, "冷蔵庫 受付番号", CFG)["total"], 1)
        out = core.search(ROWS, "合言葉 存在しない語", CFG)
        self.assertTrue(out["partial"])
        self.assertEqual(out["results"][0]["ref"], "u09aaaaaaaa")

    def test_r3b_partial_matches_are_ranked_by_shared_fragments(self):
        out = core.search(ROWS, "BOXP-900 最初に承認 金曜の夜を避ける理由", CFG)
        self.assertTrue(out["partial"])
        self.assertEqual(out["results"][0]["ref"], "u03aaaaaaaa")
        out = core.search(ROWS, "金曜の夜を避ける理由", CFG)  # 語を 1 つも含まなくても、断片が重なれば候補になる
        self.assertEqual(out["results"][0]["ref"], "u03aaaaaaaa")
        self.assertEqual(core.search(ROWS, "まったく無関係な語句です", CFG)["total"], 0)
        self.assertEqual(core.search(ROWS, "QQ-4815", CFG)["total"], 0)  # 番号は断片にしない（48・15 だけの一致は返さない）
        self.assertEqual(core.search(ROWS, "QQ-4815 31", CFG)["total"], 2)  # 語の 1 つ（31）がそのまま当たる発言（通知と受付番号）は一部一致

    def test_r1b_earlier_recall_results_are_not_searched(self):
        rows = ROWS + [core.Line("r99aaaaaaaaaa", "tool", "recall", 1600.0, '{"query": "青い傘", "results": [{"snippet": "合言葉は「青い傘」"}]}')]
        out = core.search(rows, "青い傘", CFG)
        self.assertEqual([h["ref"] for h in out["results"]], ["u09aaaaaaaa"])

    def test_r5_newest_first_limit_and_roles(self):
        out = core.search(ROWS, "BOXP-900", CFG)
        self.assertEqual([h["ref"] for h in out["results"]], ["u09aaaaaaaa", "u03aaaaaaaa"])
        self.assertEqual(len(core.search(ROWS, "BOXP-900", CFG, limit=1)["results"]), 1)
        self.assertEqual(core.search(ROWS, "BOXP-900", CFG, limit=1)["total"], 2)
        self.assertEqual(core.search(ROWS, "RX-55731", CFG, roles=["user"])["total"], 0)

    def test_r6_ascii_case_is_ignored_and_bytes_are_matched(self):
        self.assertEqual(core.search(ROWS, "rx-55731", CFG)["total"], 1)
        self.assertEqual(core.search(ROWS, "青い傘", CFG)["total"], 1)
        self.assertEqual(core.search(ROWS, "", CFG)["total"], 0)

    def test_r7_open_ref_with_neighbours_and_pages(self):
        out = core.open_ref(ROWS, "t05aaaa", CFG, around=1)
        self.assertEqual([m["ref"] for m in out["messages"]], ["u03aaaaaaaa", "t05aaaaaaaa", "u09aaaaaaaa"])
        self.assertIn("RX-55731", out["messages"][1]["text"])
        big = [core.Line("bigaaaaaaaaaa", "tool", "read_file", 1.0, "あ" * 5000)]
        p1 = core.open_ref(big, "big", CFG)
        self.assertEqual(p1["pages"], 3)
        self.assertLessEqual(len(p1["messages"][0]["text"].encode()), 6000)
        p3 = core.open_ref(big, "big", CFG, page=3)
        self.assertEqual(len((p1["messages"][0]["text"] + core.open_ref(big, "big", CFG, page=2)["messages"][0]["text"] + p3["messages"][0]["text"])), 5000)
        self.assertIn("error", core.open_ref(ROWS, "nothing", CFG))

    def test_r7b_pages_never_split_or_lose_a_character(self):
        text = "x" + "あ" * 4999 + "yz"
        big = [core.Line("bigaaaaaaaaaa", "tool", "read_file", 1.0, text)]
        pages = core.open_ref(big, "big", CFG)["pages"]
        joined = "".join(core.open_ref(big, "big", CFG, page=p)["messages"][0]["text"] for p in range(1, pages + 1))
        self.assertEqual(joined, text)

    def test_r8_open_ref_masks_secret(self):
        out = core.open_ref(ROWS, "t11", CFG)
        self.assertNotIn("7290", repr(out))
        self.assertNotIn("旧番号", repr(out))
        self.assertIn("暗証", repr(out))
        around = core.open_ref(ROWS, "u15", CFG, around=1)
        self.assertNotIn("7290", repr(around))
        self.assertIn("BOXP-902", repr(around))

    def test_r5_message_with_a_secret_word_returns_no_body(self):
        # 仕様の「伏せの例（R5）」: 値が語の前・後ろ・次の行・離れた行のどこにあっても出ない
        cases = [("パスワードは hunter です。次の件。", "hunter"), ("ひまわりがパスワード", "ひまわり"),
                 ("hunter2 is the password", "hunter2"), ("The Password is Hunter", "Hunter"),
                 ("パスワードは以下。\nメモ\nhunter", "hunter"), ("hunter\n\n\n上がﾊﾟｽﾜｰﾄﾞ", "hunter"),
                 ("暗証はひまわり", "ひまわり"), ("パスワード:\nhunter\nRX-55731 は別", "RX-55731")]
        for text, value in cases:
            masked = core.mask_secrets(text, CFG)
            self.assertTrue(masked.startswith("［伏せ: 秘密の語「") and masked.endswith("］"), masked)
            self.assertNotIn("\n", masked)
            self.assertNotIn(value, masked)
            lines = [core.Line("p01aaaaaaaaaa", "user", "", 1.0, text)]
            self.assertNotIn(value, repr(core.search(lines, value, CFG)["results"]))
            self.assertNotIn(value, repr(core.open_ref(lines, "p01", CFG)))

    def test_r5_names_every_secret_word_and_the_size(self):
        self.assertEqual(core.mask_secrets("token と password", CFG),
                         "［伏せ: 秘密の語「password」、「token」を含む発言のため、本文（18 byte）は返さない］")

    def test_r5_message_without_a_secret_word_is_returned_as_is(self):
        self.assertEqual(core.mask_secrets("RX-55731 は別", CFG), "RX-55731 は別")


if __name__ == "__main__":
    unittest.main()
