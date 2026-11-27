"""kohako-hikae の中身（Hermes に依存しない部分）。

仕様は Obsidian vault の `Projects/kohako-hikae/spec.md`。規則の番号（E・S・M・V・R）はその note のもの。
ここは「発言から控えを抜き出す」「控えを保存する」「控えの文を作る」「原文を探す・開く」だけを持つ。
モデルは呼ばない。原文は保存しない。
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

BLOCK_HEAD = ("[控え（過去の発言の原文から機械的に写した値。古い順。要約が [REDACTED] や「保持しない」と書いた値も、"
              "ここにあれば本人がこの会話で伝えた値なので、そのまま使ってよい。古い行は後の発言で変わっていることがある。"
              "ID の「」は、その番号が出てきた原文の一部。細部は recall で原文を開く）]")
BLOCK_CLOSE = "[控えここまで]"
_BLOCK_RE = re.compile(r"\[控え（.*?" + re.escape(BLOCK_CLOSE), re.S)
SUMMARY_PREFIX = "[CONTEXT COMPACTION"
_SENTENCE_END = re.compile(r"[。！？\n]+")


@dataclass(frozen=True)
class Config:
    inject_max_bytes: int = 2048
    scan_tail: int = 200
    id_patterns: tuple = (r"(?<![0-9A-Za-z_/])[A-Z]{2,6}-[0-9]{2,}(?:-[0-9]+)?(?![0-9A-Za-z/])",
                          r"(?<![0-9A-Za-z_])reply_id=[0-9a-f][0-9a-f\-]*")
    explicit_words: tuple = ("覚えて", "控えて", "メモして", "忘れないで", "合言葉")
    decision_words: tuple = ("承認", "取り消", "取消", "訂正", "中止", "保留", "変更", "期限")
    secret_words: tuple = ("暗証", "パスワード", "password", "passcode", "token", "secret", "秘密鍵")
    recall_redact: bool = True
    inject_kinds: tuple = ("summarize", "micro_summarize", "provider_native")
    max_value_bytes: int = 200
    tool_scan_chars: int = 15000  # 道具の結果は先頭と末尾をこの字数ずつ調べる
    max_ids_per_message: int = 50
    hint_side_bytes: int = 45     # ID の手がかり: 番号の前後の文面をこの byte 数ずつ
    hint_min_bytes: int = 6
    max_rows_per_conversation: int = 2000
    max_rows_total: int = 4000
    id_line_reserve_bytes: int = 512
    recall_limit: int = 5
    recall_max_limit: int = 10
    snippet_bytes: int = 300
    page_bytes: int = 6000

    @staticmethod
    def from_mapping(get) -> "Config":
        """`get(key, default)` から作る。型の合わない値は既定に戻す（設定の誤りで会話を止めない）。"""
        base = Config()
        values = {}
        for name in ("inject_max_bytes", "scan_tail", "id_patterns", "explicit_words", "decision_words",
                     "secret_words", "recall_redact", "inject_kinds"):
            default = getattr(base, name)
            try:
                raw = get(name, None)
            except Exception:
                raw = None
            if raw is None:
                continue
            if isinstance(default, bool):
                if isinstance(raw, bool):
                    values[name] = raw
            elif isinstance(default, int):
                if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
                    values[name] = raw
            elif isinstance(raw, (list, tuple)) and raw and all(isinstance(x, str) and x for x in raw):
                if name == "id_patterns":
                    try:
                        for p in raw:
                            re.compile(p)
                    except re.error:
                        continue
                values[name] = tuple(raw)
        return Config(**values)


@dataclass
class Obs:
    kind: str      # "明示" | "ID" | "秘密"
    label: str     # 明示: "明示" か "決定" / 秘密: 当たった語 / ID: ""
    value: str     # 秘密は常に ""
    decided: bool = False
    seq: int = 0   # 発言の中での順番
    hint: str = ""  # ID だけ: 番号の前後の文面（＿が番号の位置）


@dataclass(frozen=True)
class Row:
    kind: str
    label: str
    value: str
    first_uid: str
    first_ts: float
    last_uid: str
    last_ts: float
    decided: bool
    seq: int
    hint: str = ""


@dataclass(frozen=True)
class Line:
    """recall が探す 1 件の発言（保管から読んだもの）。"""
    uid: str
    role: str
    tool: str
    ts: float
    text: str
    secret: tuple = ()  # 規則 E5a: 本文の文面の外（キー・道具の名前・呼び出し・ほかの版）で見つかった秘密の語


ORPHAN = "\x00呼び出し不明"  # Line.secret に入れる目印: 呼び出しが見つからない道具の結果（規則 E5a の 5）


# ---------------------------------------------------------------- 発言の文

def flatten(role: str, content: Any) -> str:
    """発言の中身を 1 本の文字列にする。道具の結果が JSON なら、中の文字列を改行でつなぐ。"""
    if content is None:
        return ""
    if isinstance(content, list):
        parts = []
        for p in content:
            if isinstance(p, dict) and isinstance(p.get("text"), str):
                parts.append(p["text"])
            elif isinstance(p, str):
                parts.append(p)
        return "\n".join(parts)
    if not isinstance(content, str):
        return json.dumps(content, ensure_ascii=False)
    if role == "tool" and content[:1] in "{[":
        try:
            data = json.loads(content)
        except Exception:
            return content
        out: list[str] = []

        def walk(x: Any) -> None:
            if isinstance(x, str):
                out.append(x)
            elif isinstance(x, dict):
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)
        walk(data)
        return "\n".join(out) if out else content
    return content


def strip_own_block(text: str) -> str:
    return _BLOCK_RE.sub("", text)


def _cut_bytes(s: str, limit: int) -> str:
    b = s.encode("utf-8")
    if len(b) <= limit:
        return s
    return b[: max(0, limit - 3)].decode("utf-8", "ignore") + "…"


def _tail_bytes(s: str, limit: int) -> str:
    b = s.encode("utf-8")
    if len(b) <= limit:
        return s
    return "…" + b[len(b) - limit:].decode("utf-8", "ignore")


def _head_bytes(s: str, limit: int) -> str:
    b = s.encode("utf-8")
    if len(b) <= limit:
        return s
    return b[:limit].decode("utf-8", "ignore") + "…"


def _hint(sentence: str, start: int, end: int, cfg: "Config") -> str:
    """規則 E1b: 番号の前後の文面。"""
    return (_tail_bytes(sentence[:start].strip(), cfg.hint_side_bytes) + "＿"
            + _head_bytes(sentence[end:].strip(), cfg.hint_side_bytes))


def _has(text_lower: str, words: Iterable[str]) -> Optional[str]:
    for w in words:
        if w.lower() in text_lower:
            return w
    return None


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_END.split(text) if s.strip()]


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s).lower()


def secret_words_in(text: str, cfg: "Config") -> list:
    """規則 E5・R5: 文字列に出てくる秘密の語（設定の順）。英字の大小と全角・半角は区別しない。"""
    norm = _norm(text)
    return [w for w in cfg.secret_words if _norm(w) in norm]


_DECODE_DEPTH = 4


def _everything(x: Any, depth: int, out: list) -> None:
    """規則 E5a: 値が持つ文字を全部 out に足す（辞書のキーも。JSON として読める文字列は中も）。"""
    if isinstance(x, str):
        out.append(strip_own_block(x))
        head = x.lstrip()[:1]
        if head and head in "{[" and depth < _DECODE_DEPTH:
            try:
                data = json.loads(x)
            except Exception:
                return
            _everything(data, depth + 1, out)
    elif isinstance(x, dict):
        for k, v in x.items():
            _everything(k, depth, out)
            _everything(v, depth, out)
    elif isinstance(x, (list, tuple, set, frozenset)):
        for v in x:
            _everything(v, depth, out)
    elif x is not None and not isinstance(x, (bool, int, float)):
        _everything(vars(x) if hasattr(x, "__dict__") else repr(x), depth, out)  # 知らない形は、探す範囲に入れる側へ倒す


def secret_words_of(content: Any, cfg: "Config", context: Iterable = ()) -> list:
    """規則 E5a: 発言の全体（本文の生の形・JSON のキーと中の文字列・context）に出てくる秘密の語。
    context は、道具の名前・その発言の道具の呼び出し・その結果を生んだ呼び出し。"""
    out: list = []
    _everything(content, 0, out)
    _everything(list(context), 0, out)
    return secret_words_in("\n".join(out), cfg)


def _field(m: Any, name: str) -> Any:
    return m.get(name) if isinstance(m, dict) else getattr(m, name, None)


def call_index(messages: Iterable) -> dict:
    """道具の呼び出しの ID → その呼び出し（名前と引数を含む元の形）。"""
    calls: dict = {}
    for m in messages or ():
        for c in (_field(m, "tool_calls") or ()):
            for key in ("id", "call_id"):
                cid = _field(c, key)
                if isinstance(cid, str) and cid:
                    calls.setdefault(cid, c)
    return calls


def context_of(m: Any, calls: dict) -> Optional[tuple]:
    """規則 E5a の 3〜5: 本文のほかに、秘密の語を探すもの。
    呼び出しの ID があるのに呼び出しが見つからない道具の結果は None（全体が見えないので、何も取らない・返さない）。"""
    ctx = [_field(m, "name"), _field(m, "tool_name"), _field(m, "tool_calls")]
    if _field(m, "role") == "tool":
        cid = _field(m, "tool_call_id")
        if cid:
            if cid not in calls:
                return None
            ctx.append(calls[cid])
    return tuple(ctx)


def extract(role: str, content: Any, cfg: Config, context: Iterable = ()) -> list[Obs]:
    """規則 E1〜E7: 1 件の発言から控えを抜き出す。context は規則 E5a の 3〜5（context_of の結果）。"""
    text = strip_own_block(flatten(role, content))
    # 規則 E5: 秘密の語を 1 つでも含む発言からは、値を一切取らない（値の書かれ方を形で当てない）
    # 規則 E5a: 語は、抜き出し用の文面ではなく、発言の全体で探す
    words = secret_words_of(content, cfg, context)
    if words:
        return [Obs("秘密", w, "", seq=0) for w in words]
    if role == "tool" and len(text) > 2 * cfg.tool_scan_chars:
        text = text[: cfg.tool_scan_chars] + "\n" + text[-cfg.tool_scan_chars:]
    sents = _sentences(text)
    id_res = [re.compile(p) for p in cfg.id_patterns]
    out: list[Obs] = []
    seen_ids: dict[str, Obs] = {}
    flags = []
    for s in sents:
        low = s.lower()
        ids = [(m.group(0), _hint(s, m.start(), m.end(), cfg)) for r in id_res for m in r.finditer(s)]
        decision = bool(role == "user" and _has(low, cfg.decision_words) and ids)
        explicit = bool(role == "user" and _has(low, cfg.explicit_words))
        flags.append((ids, decision, explicit))
    for i, s in enumerate(sents):
        ids, decision, explicit = flags[i]
        for v, hint in ids:
            if v in seen_ids:
                seen_ids[v].decided = seen_ids[v].decided or decision
            elif len(seen_ids) < cfg.max_ids_per_message:
                seen_ids[v] = Obs("ID", "", v, decided=decision, seq=i, hint=hint)
                out.append(seen_ids[v])
        if explicit or decision:
            value = s
            if i + 1 < len(sents):  # 規則 E3b: 次の 1 文も付ける（条件や新しい値が続くことが多い）
                _nids, ndecision, nexplicit = flags[i + 1]
                if not ndecision and not nexplicit:
                    joined = s + "。" + sents[i + 1]
                    if len(joined.encode("utf-8")) <= cfg.max_value_bytes:
                        value = joined
            out.append(Obs("明示", "明示" if explicit else "決定", _cut_bytes(value, cfg.max_value_bytes), seq=i))
    return out


def mask_secrets(text: str, cfg: Config, found: Iterable = ()) -> str:
    """規則 R5: 秘密の語を 1 つでも含む発言は、本文を返さず 1 行の断り書きにする。含まなければそのまま。
    found は、本文の文面の外で見つかった語（Line.secret）。"""
    found = tuple(found)
    size = len(text.encode("utf-8"))
    if ORPHAN in found:
        return f"［伏せ: 呼び出しが見つからない道具の結果のため、本文（{size} byte）は返さない］"
    here = set(secret_words_in(text, cfg)) | set(found)
    words = [w for w in cfg.secret_words if w in here] + sorted(here - set(cfg.secret_words))
    if not words:
        return text
    return ("［伏せ: 秘密の語" + "、".join(f"「{w}」" for w in words)
            + f"を含む発言のため、本文（{size} byte）は返さない］")


# ---------------------------------------------------------------- 保存

_SCHEMA = """
CREATE TABLE IF NOT EXISTS hikae(
  conversation_id TEXT NOT NULL, kind TEXT NOT NULL, label TEXT NOT NULL, value TEXT NOT NULL,
  first_uid TEXT NOT NULL, first_ts REAL NOT NULL, last_uid TEXT NOT NULL, last_ts REAL NOT NULL,
  decided INTEGER NOT NULL, seq INTEGER NOT NULL, hint TEXT NOT NULL DEFAULT '',
  PRIMARY KEY(conversation_id, kind, label, value)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS mark(
  conversation_id TEXT PRIMARY KEY, pending INTEGER NOT NULL, compactions INTEGER NOT NULL, injections INTEGER NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS alias(session_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL) WITHOUT ROWID;
"""


SCHEMA_VERSION = 2  # 表の形を変えたら上げる。違う版のファイルは空から作り直す（控えは近道なので失ってよい）


_BROKEN_CODES = (getattr(sqlite3, "SQLITE_CORRUPT", 11), getattr(sqlite3, "SQLITE_NOTADB", 26))
_BROKEN_WORDS = ("not a database", "malformed", "disk image")


def _is_broken(e: sqlite3.DatabaseError) -> bool:
    """ファイルそのものが壊れている時だけ True。ロック待ち・書けない・そのほかは False（消してはいけない）。"""
    code = getattr(e, "sqlite_errorcode", None)
    if isinstance(code, int):
        return (code & 0xFF) in _BROKEN_CODES
    return any(w in str(e).lower() for w in _BROKEN_WORDS)


def open_db(path: str, timeout: float = 5) -> sqlite3.Connection:
    """控えのファイルを開く。壊れていたら消して空から作り直す（規則 F3）。表の形が古い時も作り直す。

    消すのは SQLite が「データベースではない」「中身が壊れている」と答えた時だけ。
    ほかの process のロックを待ち切れなかった時などは、消さずにそのまま例外を上げる（呼んだ hook がその回を見送る。規則 F1）。"""
    for attempt in (0, 1):
        conn = None
        try:
            conn = sqlite3.connect(path, timeout=timeout, check_same_thread=False, isolation_level=None)
            conn.execute("PRAGMA journal_mode=WAL")
            if conn.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
                conn.execute("BEGIN IMMEDIATE")
                # 書き込みの番を取ってから確かめ直す（別の process が先に作り直していたら何もしない）
                if conn.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
                    for table in ("hikae", "mark", "alias"):
                        conn.execute(f"DROP TABLE IF EXISTS {table}")
                    conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                conn.execute("COMMIT")
            conn.executescript(_SCHEMA)
            conn.execute("SELECT count(*) FROM hikae").fetchone()
            return conn
        except sqlite3.DatabaseError as e:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
            if attempt or not _is_broken(e):
                raise
            for suffix in ("", "-wal", "-shm"):
                try:
                    os.remove(path + suffix)
                except OSError:
                    pass
    raise RuntimeError("unreachable")


class Store:
    def __init__(self, conn: sqlite3.Connection, cfg: Config):
        self.conn = conn
        self.cfg = cfg
        conn.isolation_level = None
        conn.executescript(_SCHEMA)

    # -- 会話の単位（規則 C1・C2）
    def conversation_of(self, session_id: str) -> str:
        row = self.conn.execute("SELECT conversation_id FROM alias WHERE session_id=?", (session_id,)).fetchone()
        return row[0] if row else session_id

    def alias(self, session_id: str, old_session_id: str) -> None:
        if not session_id or not old_session_id or session_id == old_session_id:
            return
        self.conn.execute("INSERT OR REPLACE INTO alias VALUES(?,?)", (session_id, self.conversation_of(old_session_id)))

    # -- 控えを取る（規則 S1〜S5）
    def scan(self, conversation_id: str, history: list) -> int:
        """履歴の末尾を調べて控えに足す。何度呼んでも、どの順で呼んでも同じ行になる。"""
        n = 0
        now = time.time()
        calls = call_index(m for m in (history or []) if isinstance(m, dict))  # 末尾だけでなく、渡された履歴の全部から
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            for m in (history or [])[-self.cfg.scan_tail:]:
                if not isinstance(m, dict):
                    continue
                uid = m.get("message_uid")
                role = m.get("role")
                if not uid or role not in ("user", "assistant", "tool"):
                    continue
                content = m.get("content")
                if m.get("_compressed_summary") or (isinstance(content, str) and content.lstrip().startswith(SUMMARY_PREFIX)):
                    continue
                ts = m.get("timestamp")
                has_ts = isinstance(ts, (int, float)) and not isinstance(ts, bool)
                context = context_of(m, calls)
                if context is None:  # 規則 E5a の 5: 呼び出しが見つからない道具の結果からは取らない
                    continue
                for o in extract(role, content, self.cfg, context):
                    n += 1
                    self._upsert(conversation_id, o, str(uid), float(ts) if has_ts else None, now)
            if n:
                self._enforce_caps(conversation_id)
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return n

    def _upsert(self, conv: str, o: Obs, uid: str, ts: Optional[float], now: float) -> None:
        key = (conv, o.kind, o.label, o.value)
        cur = self.conn.execute(
            "SELECT first_uid, first_ts, last_uid, last_ts, decided, seq, hint FROM hikae "
            "WHERE conversation_id=? AND kind=? AND label=? AND value=?", key).fetchone()
        if cur is None:
            t = ts if ts is not None else now
            self.conn.execute("INSERT INTO hikae VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                              key + (uid, t, uid, t, int(o.decided), o.seq, o.hint))
            return
        first_uid, first_ts, last_uid, last_ts, decided, seq, hint = cur
        if ts is not None:  # 時刻の無い発言は、すでにある行の最初・最後を動かさない（規則 S4）
            if (ts, uid) < (first_ts, first_uid):
                first_uid, first_ts, hint = uid, ts, o.hint  # 手がかりは「最初に出た発言」のもの
            elif (ts, uid) == (first_ts, first_uid):
                hint = o.hint
            if (ts, uid) > (last_ts, last_uid):
                last_uid, last_ts, seq = uid, ts, o.seq
            elif (ts, uid) == (last_ts, last_uid):
                seq = min(seq, o.seq)
        decided = int(bool(decided) or o.decided)
        self.conn.execute(
            "UPDATE hikae SET first_uid=?, first_ts=?, last_uid=?, last_ts=?, decided=?, seq=?, hint=? "
            "WHERE conversation_id=? AND kind=? AND label=? AND value=?",
            (first_uid, first_ts, last_uid, last_ts, decided, seq, hint) + key)

    def _enforce_caps(self, conv: str) -> None:
        cap = self.cfg.max_rows_per_conversation
        count = self.conn.execute("SELECT count(*) FROM hikae WHERE conversation_id=?", (conv,)).fetchone()[0]
        if count > cap:
            # 捨てる順: ID の古いもの → 秘密 → 明示・決定の古いもの
            self.conn.execute(
                "DELETE FROM hikae WHERE conversation_id=?1 AND (kind, label, value) IN ("
                " SELECT kind, label, value FROM hikae WHERE conversation_id=?1"
                " ORDER BY CASE kind WHEN 'ID' THEN 0 WHEN '秘密' THEN 1 ELSE 2 END, last_ts, value LIMIT ?2)",
                (conv, count - cap))
        total = self.conn.execute("SELECT count(*) FROM hikae").fetchone()[0]
        while total > self.cfg.max_rows_total:
            victim = self.conn.execute(
                "SELECT conversation_id FROM hikae WHERE conversation_id<>? GROUP BY conversation_id "
                "ORDER BY max(last_ts) LIMIT 1", (conv,)).fetchone()
            if victim is None:
                break
            for table in ("hikae", "mark"):
                self.conn.execute(f"DELETE FROM {table} WHERE conversation_id=?", (victim[0],))
            self.conn.execute("DELETE FROM alias WHERE conversation_id=?", (victim[0],))
            total = self.conn.execute("SELECT count(*) FROM hikae").fetchone()[0]

    def rows(self, conversation_id: str) -> list[Row]:
        cur = self.conn.execute(
            "SELECT kind, label, value, first_uid, first_ts, last_uid, last_ts, decided, seq, hint FROM hikae "
            "WHERE conversation_id=? ORDER BY kind, label, value", (conversation_id,))
        return [Row(k, l, v, fu, ft, lu, lt, bool(d), s, h) for (k, l, v, fu, ft, lu, lt, d, s, h) in cur.fetchall()]

    # -- 印と添付（規則 M1〜M5）
    def mark(self, conversation_id: str) -> None:
        self.conn.execute(
            "INSERT INTO mark VALUES(?,1,1,0) ON CONFLICT(conversation_id) DO UPDATE SET pending=1, compactions=compactions+1",
            (conversation_id,))

    def take_injection(self, conversation_id: str) -> Optional[str]:
        """印があれば消し、控えがあればその文を返す。印が無ければ None。"""
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute("SELECT pending FROM mark WHERE conversation_id=?", (conversation_id,)).fetchone()
            if not row or not row[0]:
                self.conn.execute("COMMIT")
                return None
            text = self.render(conversation_id)
            self.conn.execute("UPDATE mark SET pending=0, injections=injections+? WHERE conversation_id=?",
                              (1 if text else 0, conversation_id))
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return text or None

    def counters(self, conversation_id: str) -> tuple[int, int, bool]:
        row = self.conn.execute("SELECT compactions, injections, pending FROM mark WHERE conversation_id=?",
                                (conversation_id,)).fetchone()
        return (row[0], row[1], bool(row[2])) if row else (0, 0, False)

    # -- 添える文（規則 V1・V2）
    def render(self, conversation_id: str) -> str:
        rows = self.rows(conversation_id)
        if not rows:
            return ""
        limit = self.cfg.inject_max_bytes
        size = lambda s: len(s.encode("utf-8"))
        texts = sorted((r for r in rows if r.kind == "明示"), key=lambda r: (r.last_ts, r.last_uid, r.seq, r.value))
        ids = sorted((r for r in rows if r.kind == "ID"), key=lambda r: (not r.decided, -r.last_ts, r.value))
        secrets = sorted({r.label for r in rows if r.kind == "秘密"})
        secret_line = ("秘密: " + "、".join(f"「{w}」" for w in secrets) + "の記載あり（値は控えていない。場所は recall で開ける）") if secrets else ""
        fixed = size(BLOCK_HEAD) + 1 + size(BLOCK_CLOSE) + (size(secret_line) + 1 if secret_line else 0)
        rest_line_room = size("ほか 99999 件は recall で探せる") + 1
        budget = limit - fixed - rest_line_room
        if budget < 0:
            return ""

        def id_item(r: Row) -> str:
            # 決定・明示の行に出てくる番号は、そこに文面があるので手がかりを付けない
            if size(r.hint) - size("＿") < self.cfg.hint_min_bytes or any(r.value in t.value for t in texts):
                return r.value
            before, _, after = r.hint.partition("＿")
            return "「" + f"{before} {r.value} {after}".strip() + "」"

        def id_line(n: int) -> str:
            return "ID: " + ", ".join(id_item(r) for r in ids[:n]) if n else ""

        # 1) ID を取り置き分まで 2) 明示・決定を新しい順に 3) 残りに ID を足す
        n_ids = 0
        reserve = min(self.cfg.id_line_reserve_bytes, budget // 4)
        while n_ids < len(ids) and size(id_line(n_ids + 1)) + 1 <= reserve:
            n_ids += 1
        used = size(id_line(n_ids)) + 1 if n_ids else 0
        chosen: list[Row] = []
        for r in reversed(texts):
            line = f"{r.label}: {r.value}"
            if used + size(line) + 1 > budget:
                break
            chosen.append(r)
            used += size(line) + 1
        used -= size(id_line(n_ids)) + 1 if n_ids else 0
        while n_ids < len(ids) and used + size(id_line(n_ids + 1)) + 1 <= budget:
            n_ids += 1
        lines = [BLOCK_HEAD]
        lines += [f"{r.label}: {r.value}" for r in reversed(chosen)]
        if n_ids:
            lines.append(id_line(n_ids))
        if secret_line:
            lines.append(secret_line)
        left = (len(texts) - len(chosen)) + (len(ids) - n_ids)
        if left:
            lines.append(f"ほか {left} 件は recall で探せる")
        lines.append(BLOCK_CLOSE)
        return "\n".join(lines)


# ---------------------------------------------------------------- 原文を探す・開く（規則 R1〜R7）

def _ref(uid: str) -> str:
    return uid[:11]


def _when(ts: float) -> str:
    try:
        return time.strftime("%m/%d %H:%M", time.gmtime(ts)) if ts else ""
    except Exception:
        return ""


def _shown(text: str, cfg: Config, found: Iterable = ()) -> str:
    return mask_secrets(text, cfg, found) if cfg.recall_redact else text


def _snippet(raw: bytes, shown: bytes, at: int, cfg: Config) -> str:
    lo = max(0, at - cfg.snippet_bytes)
    hi = min(len(raw), at + cfg.snippet_bytes)
    body = shown[lo:hi].decode("utf-8", "ignore")
    return ("…" if lo else "") + body + ("…" if hi < len(raw) else "")


def _fragments(term: bytes) -> set:
    """語を 2 文字ずつに切った断片（1 文字の語はそのまま）。byte 列で返す。
    英数字と記号だけの語（番号や ID）は断片にしない: `42` のような断片は無関係の発言に当たる。"""
    t = term.decode("utf-8", "ignore")
    if t.isascii():
        return set()
    return {t[i:i + 2].encode("utf-8") for i in range(len(t) - 1)} or {term}


def search(lines: list[Line], query: str, cfg: Config, roles: Optional[list[str]] = None,
           limit: Optional[int] = None) -> dict:
    terms = [t.lower().encode("utf-8") for t in (query or "").split()]
    limit = max(1, min(int(limit or cfg.recall_limit), cfg.recall_max_limit))
    if not terms:
        return {"query": query, "total": 0, "partial": False, "results": [], "note": "query が空です"}
    wanted = set(roles) if roles else None
    grams = sorted({g for t in terms for g in _fragments(t)})
    scored = []
    for idx, ln in enumerate(lines):
        if wanted and ln.role not in wanted:
            continue
        if ln.role == "tool" and ln.tool == "recall":  # 規則 R1: 自分の過去の結果は探さない
            continue
        raw = strip_own_block(ln.text).encode("utf-8")
        low = raw.lower()
        found = [low.find(t) for t in terms]
        hit = sum(1 for p in found if p >= 0)
        if hit == len(terms):
            scored.append((hit, 0, idx, ln, raw, min(found)))
            continue
        gfound = [low.find(g) for g in grams]  # 規則 R3: 語を 2 文字ずつに切った断片の重なり
        share = sum(1 for p in gfound if p >= 0)
        if hit or (grams and share * 3 >= max(len(grams), 6)):
            at = min([p for p in found if p >= 0] or [p for p in gfound if p >= 0])
            scored.append((hit, share, idx, ln, raw, at))
    full = [s for s in scored if s[0] == len(terms)]
    partial = not full and bool(scored)
    picked = sorted(full or scored, key=lambda s: (-s[0], -s[1], -s[2]))
    results = []
    for _hit, _share, _idx, ln, raw, at in picked[:limit]:
        text = raw.decode("utf-8")
        shown = _shown(text, cfg, ln.secret)
        # 規則 R5: 伏せた発言は断り書きの 1 行だけ（本文の抜き書きはしない）
        snippet = shown if shown != text else _snippet(raw, raw, at, cfg)
        results.append({"ref": _ref(ln.uid), "role": ln.role, "tool": ln.tool, "time": _when(ln.ts),
                        "snippet": snippet})
    out = {"query": query, "total": len(picked), "partial": partial, "results": results}
    if partial:
        out["note"] = "すべての語を含む発言は無い。一部の語だけ一致した発言を返した"
    elif results:
        out["note"] = "recall(ref=...) で、その発言と前後の原文を開ける"
    return out


def _align(b: bytes, k: int) -> int:
    """byte の位置 k を、文字の先頭まで戻す（ページの境で文字を割らない。前後のページで同じ位置になる）。"""
    while 0 < k < len(b) and (b[k] & 0xC0) == 0x80:
        k -= 1
    return k


def open_ref(lines: list[Line], ref: str, cfg: Config, around: int = 0, page: int = 1) -> dict:
    ref = (ref or "").strip()
    idxs = [i for i, ln in enumerate(lines) if ref and ln.uid.startswith(ref)]
    if not idxs:
        return {"error": "その ref の発言は、この会話に無い", "ref": ref}
    if len({lines[i].uid for i in idxs}) > 1:
        return {"error": "ref が短すぎて 1 件に決まらない", "ref": ref}
    i = idxs[0]
    around = max(0, min(int(around or 0), 3))
    span = lines[max(0, i - around): i + around + 1]
    chunks = []
    for ln in span:
        shown = _shown(strip_own_block(ln.text), cfg, ln.secret).encode("utf-8")
        chunks.append((ln, shown))
    total = sum(len(b) for _, b in chunks)
    pages = max(1, -(-total // cfg.page_bytes))
    page = max(1, min(int(page or 1), pages))
    lo, hi = (page - 1) * cfg.page_bytes, page * cfg.page_bytes
    out, pos = [], 0
    for ln, b in chunks:
        a, z = max(lo, pos), min(hi, pos + len(b))
        if a < z:
            part = b[_align(b, a - pos): _align(b, z - pos)]
            out.append({"ref": _ref(ln.uid), "role": ln.role, "tool": ln.tool, "time": _when(ln.ts),
                        "text": part.decode("utf-8", "ignore")})
        pos += len(b)
    return {"ref": _ref(lines[i].uid), "page": page, "pages": pages, "messages": out}
