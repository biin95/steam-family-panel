"""SQLite 数据层：schema 与常用读写。"""
import json
import os
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS family_group (
  family_groupid TEXT PRIMARY KEY,
  name TEXT,
  free_spots INTEGER,
  fetched_at TEXT
);

CREATE TABLE IF NOT EXISTS members (
  steamid TEXT PRIMARY KEY,
  personaname TEXT,
  avatar TEXT,
  role INTEGER,
  time_joined INTEGER
);

CREATE TABLE IF NOT EXISTS apps (
  appid INTEGER PRIMARY KEY,
  name TEXT,
  app_type INTEGER,
  exclude_reason INTEGER,
  owner_steamids TEXT,
  rt_playtime INTEGER,
  rt_time_acquired INTEGER,
  rt_last_played INTEGER,
  playable INTEGER,
  fetched_at TEXT,
  capsule_filename TEXT,
  img_icon_hash TEXT
);

CREATE TABLE IF NOT EXISTS store_meta (
  appid INTEGER PRIMARY KEY,
  genres TEXT,
  categories TEXT,
  header_image TEXT,
  release_date TEXT,
  developers TEXT,
  publishers TEXT,
  metacritic INTEGER,
  recommendations_total INTEGER,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS reviews (
  appid INTEGER PRIMARY KEY,
  total_positive INTEGER,
  total_negative INTEGER,
  review_score INTEGER,
  review_score_desc TEXT,
  total_positive_ratio REAL,
  recent_positive_ratio REAL,
  review_count INTEGER,
  review_label TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS price_snapshot (
  appid INTEGER PRIMARY KEY,
  current_price INTEGER,
  original_price INTEGER,
  discount_pct INTEGER,
  lowest_price INTEGER,
  is_lowest INTEGER,           -- 1 史低 / 0 非史低
  source TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS price_history (
  appid INTEGER,
  date TEXT,
  price INTEGER,
  original INTEGER,
  discount_pct INTEGER,
  PRIMARY KEY (appid, date)
);

CREATE TABLE IF NOT EXISTS my_playtime (
  appid INTEGER PRIMARY KEY,
  playtime_forever INTEGER,
  playtime_2weeks INTEGER
);

CREATE TABLE IF NOT EXISTS refresh_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at TEXT,
  ended_at TEXT,
  scope TEXT,
  ok INTEGER,
  message TEXT
);

CREATE TABLE IF NOT EXISTS global_deals (
  appid INTEGER PRIMARY KEY,
  name TEXT,
  capsule_image TEXT,
  discount_pct INTEGER,
  current_price INTEGER,
  original_price INTEGER,
  total_positive_ratio REAL,
  recent_positive_ratio REAL,
  review_count INTEGER,
  review_label TEXT,
  lowest_price INTEGER,
  is_lowest INTEGER,            -- 1 史低 / 0 非
  source TEXT,
  fetched_at TEXT
);
"""


def connect(db_path):
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    con = sqlite3.connect(db_path, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def migrate(con):
    """老库补列（CREATE TABLE IF NOT EXISTS 不会给已存在的表加列）。"""
    cols = {r[1] for r in con.execute("PRAGMA table_info(apps)")}
    if "capsule_filename" not in cols:
        con.execute("ALTER TABLE apps ADD COLUMN capsule_filename TEXT")
    if "img_icon_hash" not in cols:
        con.execute("ALTER TABLE apps ADD COLUMN img_icon_hash TEXT")

    rcols = {r[1] for r in con.execute("PRAGMA table_info(reviews)")}
    for c, typ in (("total_positive_ratio", "REAL"), ("recent_positive_ratio", "REAL"),
                   ("review_count", "INTEGER"), ("review_label", "TEXT")):
        if c not in rcols:
            con.execute("ALTER TABLE reviews ADD COLUMN %s %s" % (c, typ))
    con.commit()


def init_db(db_path):
    con = connect(db_path)
    con.executescript(SCHEMA)
    con.commit()
    migrate(con)
    return con


def get_meta(con, key, default=None):
    row = con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(con, key, value):
    con.execute(
        "INSERT INTO meta(key,value) VALUES(?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)),
    )
    con.commit()


# --------------------------------------------------------------- writes
def upsert_family(con, fg, fetched_at):
    """fg = decoded GetFamilyGroupForUser (含 family_group.members)."""
    g = fg.get("family_group") or {}
    gid = str(fg.get("family_groupid", ""))
    con.execute(
        "INSERT INTO family_group(family_groupid,name,free_spots,fetched_at) VALUES(?,?,?,?) "
        "ON CONFLICT(family_groupid) DO UPDATE SET name=excluded.name,"
        "free_spots=excluded.free_spots, fetched_at=excluded.fetched_at",
        (gid, g.get("name", ""), g.get("free_spots", 0), fetched_at),
    )
    for m in g.get("members", []):
        con.execute(
            "INSERT INTO members(steamid,role,time_joined) VALUES(?,?,?) "
            "ON CONFLICT(steamid) DO UPDATE SET role=excluded.role, time_joined=excluded.time_joined",
            (m["steamid"], m.get("role", 0), m.get("time_joined", 0)),
        )
    con.commit()


def upsert_member_profile(con, steamid, personaname, avatar):
    con.execute(
        "UPDATE members SET personaname=?, avatar=? WHERE steamid=?",
        (personaname, avatar, str(steamid)),
    )
    con.commit()


def upsert_apps(con, apps, fetched_at):
    for a in apps:
        playable = 1 if (int(a.get("app_type", 1)) == 1 and int(a.get("exclude_reason", 0)) == 0) else 0
        con.execute(
            "INSERT INTO apps(appid,name,app_type,exclude_reason,owner_steamids,rt_playtime,"
            "rt_time_acquired,rt_last_played,playable,fetched_at,capsule_filename,img_icon_hash) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(appid) DO UPDATE SET name=excluded.name, app_type=excluded.app_type, "
            "exclude_reason=excluded.exclude_reason, owner_steamids=excluded.owner_steamids, "
            "rt_playtime=excluded.rt_playtime, rt_time_acquired=excluded.rt_time_acquired, "
            "rt_last_played=excluded.rt_last_played, playable=excluded.playable, "
            "fetched_at=excluded.fetched_at, capsule_filename=excluded.capsule_filename, "
            "img_icon_hash=excluded.img_icon_hash",
            (
                int(a["appid"]),
                a.get("name", ""),
                int(a.get("app_type", 1)),
                int(a.get("exclude_reason", 0)),
                json.dumps(a.get("owner_steamids", [])),
                int(a.get("rt_playtime", 0)),
                int(a.get("rt_time_acquired", 0)),
                int(a.get("rt_last_played", 0)),
                playable,
                fetched_at,
                a.get("capsule_filename", ""),
                a.get("img_icon_hash", ""),
            ),
        )
    con.commit()


def upsert_store_meta(con, rows, updated_at):
    for r in rows:
        con.execute(
            "INSERT INTO store_meta(appid,genres,categories,header_image,release_date,developers,"
            "publishers,metacritic,recommendations_total,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(appid) DO UPDATE SET genres=excluded.genres, categories=excluded.categories, "
            "header_image=excluded.header_image, release_date=excluded.release_date, "
            "developers=excluded.developers, publishers=excluded.publishers, metacritic=excluded.metacritic, "
            "recommendations_total=excluded.recommendations_total, updated_at=excluded.updated_at",
            (
                int(r["appid"]),
                json.dumps(r.get("genres", []), ensure_ascii=False),
                json.dumps(r.get("categories", []), ensure_ascii=False),
                r.get("header_image", ""),
                r.get("release_date", ""),
                r.get("developers", ""),
                r.get("publishers", ""),
                r.get("metacritic"),
                r.get("recommendations_total"),
                updated_at,
            ),
        )
    con.commit()


def upsert_reviews(con, rows, updated_at):
    for r in rows:
        con.execute(
            "INSERT INTO reviews(appid,total_positive,total_negative,review_score,review_score_desc,updated_at) "
            "VALUES(?,?,?,?,?,?) ON CONFLICT(appid) DO UPDATE SET total_positive=excluded.total_positive, "
            "total_negative=excluded.total_negative, review_score=excluded.review_score, "
            "review_score_desc=excluded.review_score_desc, updated_at=excluded.updated_at",
            (
                int(r["appid"]),
                r.get("total_positive"),
                r.get("total_negative"),
                r.get("review_score"),
                r.get("review_score_desc", ""),
                updated_at,
            ),
        )
    con.commit()


def upsert_review_ratios(con, rows, updated_at):
    """写入 Steam 好评率（ratio 0-100），来自 global_deals 或商店 app 页解析。"""
    for r in rows:
        con.execute(
            "INSERT INTO reviews(appid,total_positive_ratio,recent_positive_ratio,review_count,review_label,updated_at) "
            "VALUES(?,?,?,?,?,?) ON CONFLICT(appid) DO UPDATE SET "
            "total_positive_ratio=excluded.total_positive_ratio, recent_positive_ratio=excluded.recent_positive_ratio, "
            "review_count=excluded.review_count, review_label=excluded.review_label, updated_at=excluded.updated_at",
            (
                int(r["appid"]),
                r.get("total_positive_ratio"),
                r.get("recent_positive_ratio"),
                r.get("review_count"),
                r.get("review_label", ""),
                updated_at,
            ),
        )
    con.commit()


def upsert_price_snapshot(con, rows, updated_at):
    for r in rows:
        con.execute(
            "INSERT INTO price_snapshot(appid,current_price,original_price,discount_pct,lowest_price,"
            "is_lowest,source,updated_at) VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(appid) DO UPDATE SET current_price=excluded.current_price, "
            "original_price=excluded.original_price, discount_pct=excluded.discount_pct, "
            "lowest_price=excluded.lowest_price, is_lowest=excluded.is_lowest, "
            "source=excluded.source, updated_at=excluded.updated_at",
            (
                int(r["appid"]),
                r.get("current_price"),
                r.get("original_price"),
                r.get("discount_pct"),
                r.get("lowest_price"),
                r.get("is_lowest", 0),
                r.get("source", ""),
                updated_at,
            ),
        )
        con.execute(
            "INSERT INTO price_history(appid,date,price,original,discount_pct) VALUES(?,?,?,?,?) "
            "ON CONFLICT(appid,date) DO UPDATE SET price=excluded.price, original=excluded.original, "
            "discount_pct=excluded.discount_pct",
            (
                int(r["appid"]),
                updated_at[:10],
                r.get("current_price"),
                r.get("original_price"),
                r.get("discount_pct"),
            ),
        )
    con.commit()


def upsert_my_playtime(con, rows):
    for r in rows:
        con.execute(
            "INSERT INTO my_playtime(appid,playtime_forever,playtime_2weeks) VALUES(?,?,?) "
            "ON CONFLICT(appid) DO UPDATE SET playtime_forever=excluded.playtime_forever, "
            "playtime_2weeks=excluded.playtime_2weeks",
            (int(r["appid"]), int(r.get("playtime_forever", 0)), int(r.get("playtime_2weeks", 0))),
        )
    con.commit()


def log_refresh(con, started_at, ended_at, scope, ok, message):
    con.execute(
        "INSERT INTO refresh_log(started_at,ended_at,scope,ok,message) VALUES(?,?,?,?,?)",
        (started_at, ended_at, scope, 1 if ok else 0, message[:2000]),
    )
    con.commit()


def upsert_global_deals(con, rows, fetched_at):
    for r in rows:
        con.execute(
            "INSERT INTO global_deals(appid,name,capsule_image,discount_pct,current_price,"
            "original_price,total_positive_ratio,recent_positive_ratio,review_count,review_label,"
            "lowest_price,is_lowest,source,fetched_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(appid) DO UPDATE SET name=excluded.name, capsule_image=excluded.capsule_image, "
            "discount_pct=excluded.discount_pct, current_price=excluded.current_price, "
            "original_price=excluded.original_price, total_positive_ratio=excluded.total_positive_ratio, "
            "recent_positive_ratio=excluded.recent_positive_ratio, review_count=excluded.review_count, "
            "review_label=excluded.review_label, lowest_price=excluded.lowest_price, "
            "is_lowest=excluded.is_lowest, source=excluded.source, fetched_at=excluded.fetched_at",
            (
                int(r["appid"]),
                r.get("name", ""),
                r.get("capsule_image", ""),
                int(r.get("discount_pct") or 0),
                r.get("current_price"),
                r.get("original_price"),
                r.get("total_positive_ratio"),
                r.get("recent_positive_ratio"),
                r.get("review_count"),
                r.get("review_label", ""),
                r.get("lowest_price"),
                r.get("is_lowest", 0),
                r.get("source", ""),
                fetched_at,
            ),
        )
    con.commit()


def load_global_deals(con):
    rows = con.execute("SELECT * FROM global_deals").fetchall()
    return [dict(r) for r in rows]


# --------------------------------------------------------------- reads
def load_apps(con, playable_only=False):
    sql = """
    SELECT a.*,
           sm.genres, sm.categories, sm.header_image, sm.release_date,
           sm.developers, sm.publishers, sm.metacritic, sm.recommendations_total,
           r.total_positive, r.total_negative, r.review_score, r.review_score_desc,
           r.total_positive_ratio, r.recent_positive_ratio, r.review_count, r.review_label,
           ps.current_price, ps.original_price, ps.discount_pct,
           ps.lowest_price, ps.is_lowest, ps.source AS price_source, ps.updated_at AS price_updated_at,
           mp.playtime_forever, mp.playtime_2weeks
    FROM apps a
    LEFT JOIN store_meta sm ON sm.appid = a.appid
    LEFT JOIN reviews r ON r.appid = a.appid
    LEFT JOIN price_snapshot ps ON ps.appid = a.appid
    LEFT JOIN my_playtime mp ON mp.appid = a.appid
    """
    if playable_only:
        sql += " WHERE a.playable = 1"
    sql += " ORDER BY a.appid"
    rows = con.execute(sql).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        for k in ("owner_steamids", "genres", "categories"):
            try:
                d[k] = json.loads(d.get(k) or "[]")
            except Exception:
                d[k] = []
        out.append(d)
    return out


def load_members(con):
    rows = con.execute(
        "SELECT steamid,personaname,avatar,role,time_joined FROM members ORDER BY time_joined"
    ).fetchall()
    return [dict(r) for r in rows]


def load_family(con):
    row = con.execute("SELECT * FROM family_group ORDER BY fetched_at DESC LIMIT 1").fetchone()
    return dict(row) if row else None
