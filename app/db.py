import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta

JST = timezone(timedelta(hours=9))
DB_PATH = os.getenv("SQLITE_PATH", "polls.db")
ENGINE = os.getenv("db_engine", "sqlite").lower()

# --- 接続 ---

def _connect_sqlite():
    con = sqlite3.connect(DB_PATH)
    return con

def _connect_mysql():
    import pymysql
    con = pymysql.connect(
        host=os.getenv("mysql_host", "127.0.0.1"),
        port=int(os.getenv("mysql_port", "3306")),
        user=os.getenv("mysql_user", "root"),
        password=os.getenv("mysql_password", ""),
        database=os.getenv("mysql_db", "pollbot"),
        charset="utf8mb4",
        autocommit=False,
        cursorclass=pymysql.cursors.Cursor,
    )
    return con

def connect():
    return _connect_mysql() if ENGINE == "mysql" else _connect_sqlite()

# SQLiteは ? 、MySQLは %s プレースホルダ
def q(sql: str) -> str:
    return sql.replace("?", "%s") if ENGINE == "mysql" else sql

@contextmanager
def session():
    con = connect()
    try:
        yield con
        con.commit()
    finally:
        con.close()

# 汎用
now_jst = lambda: datetime.now(JST)
