"""
SQLite 数据库模块，替代所有 CSV 文件的读写操作。
数据库文件：trader.db（与脚本同目录）
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime
from contextlib import contextmanager

DB_PATH = os.path.join(os.path.dirname(__file__), "trader.db")


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    """建表（如果不存在）"""
    with get_conn() as conn:
        conn.executescript("""
        -- 开仓记录（原 open_log.csv）
        CREATE TABLE IF NOT EXISTS open_log (
            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
            open_time          TEXT,
            close_time         TEXT,
            symbol             TEXT,
            side               TEXT,
            change_pct         REAL,
            market_cap_usd     TEXT,
            circulating_supply TEXT,
            btc_change_pct     REAL,
            symbol_funding_rate REAL,
            oi_change_pct      REAL,
            long_short_ratio   REAL,
            open_commission    REAL,
            entry_price        REAL,
            close_price        REAL,
            position_amt       REAL,
            unrealized_pnl     REAL,
            roe_pct            REAL,
            leverage           INTEGER,
            close_commission   REAL,
            close_reason       TEXT
        );

        -- 批次汇总（原 batch_summary_log.csv）
        CREATE TABLE IF NOT EXISTS batch_summary (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            close_time  TEXT,
            long_count  INTEGER,
            long_pnl    REAL,
            short_count INTEGER,
            short_pnl   REAL,
            total_pnl   REAL
        );

        -- 策略事件（原 events_log.csv）
        CREATE TABLE IF NOT EXISTS events_log (
            id     INTEGER PRIMARY KEY AUTOINCREMENT,
            time   TEXT,
            event  TEXT,
            detail TEXT
        );

        -- 持仓快照汇总（原 positions_log.csv）
        CREATE TABLE IF NOT EXISTS positions_log (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            time         TEXT,
            balance_usdt REAL,
            long_count   INTEGER,
            long_pnl     REAL,
            short_count  INTEGER,
            short_pnl    REAL,
            total_pnl    REAL,
            funding_fee  REAL
        );

        -- 持仓快照明细（原 positions_detail_log.csv）
        CREATE TABLE IF NOT EXISTS positions_detail (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            time            TEXT,
            symbol          TEXT,
            side            TEXT,
            entry_price     REAL,
            mark_price      REAL,
            position_amt    REAL,
            unrealized_pnl  REAL,
            roe_pct         REAL
        );

        -- 4h 周期虚拟盘：每 4 小时一个窗口，组内 +10u 提前平仓
        CREATE TABLE IF NOT EXISTS virtual_log_4h (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            open_time           TEXT,
            window_end          TEXT,
            close_time          TEXT,
            close_reason        TEXT,
            symbol              TEXT,
            side                TEXT,
            change_pct          REAL,
            market_cap_usd      TEXT,
            circulating_supply  TEXT,
            has_mcap            INTEGER,
            btc_change_pct      REAL,
            symbol_funding_rate REAL,
            oi_change_pct       REAL,
            long_short_ratio    REAL,
            entry_price         REAL,
            close_price         REAL,
            unrealized_pnl      REAL,
            roe_pct             REAL
        );
        CREATE INDEX IF NOT EXISTS idx_virtual_log_4h_open_time ON virtual_log_4h(open_time);
        CREATE INDEX IF NOT EXISTS idx_virtual_log_4h_window_end ON virtual_log_4h(window_end);

        -- 4h 周期虚拟盘持仓快照（即使已组内平仓，仍持续到 window_end）
        CREATE TABLE IF NOT EXISTS virtual_detail_4h (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            time            TEXT,
            log_id          INTEGER,
            symbol          TEXT,
            side            TEXT,
            entry_price     REAL,
            mark_price      REAL,
            unrealized_pnl  REAL,
            roe_pct         REAL,
            is_post_close   INTEGER
        );
        CREATE INDEX IF NOT EXISTS idx_virtual_detail_4h_time ON virtual_detail_4h(time);
        CREATE INDEX IF NOT EXISTS idx_virtual_detail_4h_log_id ON virtual_detail_4h(log_id);

        -- 8h 周期虚拟盘
        CREATE TABLE IF NOT EXISTS virtual_log_8h (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            open_time           TEXT,
            window_end          TEXT,
            close_time          TEXT,
            close_reason        TEXT,
            symbol              TEXT,
            side                TEXT,
            change_pct          REAL,
            market_cap_usd      TEXT,
            circulating_supply  TEXT,
            has_mcap            INTEGER,
            btc_change_pct      REAL,
            symbol_funding_rate REAL,
            oi_change_pct       REAL,
            long_short_ratio    REAL,
            entry_price         REAL,
            close_price         REAL,
            unrealized_pnl      REAL,
            roe_pct             REAL
        );
        CREATE INDEX IF NOT EXISTS idx_virtual_log_8h_open_time ON virtual_log_8h(open_time);
        CREATE INDEX IF NOT EXISTS idx_virtual_log_8h_window_end ON virtual_log_8h(window_end);

        CREATE TABLE IF NOT EXISTS virtual_detail_8h (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            time            TEXT,
            log_id          INTEGER,
            symbol          TEXT,
            side            TEXT,
            entry_price     REAL,
            mark_price      REAL,
            unrealized_pnl  REAL,
            roe_pct         REAL,
            is_post_close   INTEGER
        );
        CREATE INDEX IF NOT EXISTS idx_virtual_detail_8h_time ON virtual_detail_8h(time);
        CREATE INDEX IF NOT EXISTS idx_virtual_detail_8h_log_id ON virtual_detail_8h(log_id);

        -- 12h 周期虚拟盘
        CREATE TABLE IF NOT EXISTS virtual_log_12h (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            open_time           TEXT,
            window_end          TEXT,
            close_time          TEXT,
            close_reason        TEXT,
            symbol              TEXT,
            side                TEXT,
            change_pct          REAL,
            market_cap_usd      TEXT,
            circulating_supply  TEXT,
            has_mcap            INTEGER,
            btc_change_pct      REAL,
            symbol_funding_rate REAL,
            oi_change_pct       REAL,
            long_short_ratio    REAL,
            entry_price         REAL,
            close_price         REAL,
            unrealized_pnl      REAL,
            roe_pct             REAL
        );
        CREATE INDEX IF NOT EXISTS idx_virtual_log_12h_open_time ON virtual_log_12h(open_time);
        CREATE INDEX IF NOT EXISTS idx_virtual_log_12h_window_end ON virtual_log_12h(window_end);

        CREATE TABLE IF NOT EXISTS virtual_detail_12h (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            time            TEXT,
            log_id          INTEGER,
            symbol          TEXT,
            side            TEXT,
            entry_price     REAL,
            mark_price      REAL,
            unrealized_pnl  REAL,
            roe_pct         REAL,
            is_post_close   INTEGER
        );
        CREATE INDEX IF NOT EXISTS idx_virtual_detail_12h_time ON virtual_detail_12h(time);
        CREATE INDEX IF NOT EXISTS idx_virtual_detail_12h_log_id ON virtual_detail_12h(log_id);

        -- 24h 周期虚拟盘（窗口逻辑，含 +10U 提前平；取代旧主模拟盘）
        CREATE TABLE IF NOT EXISTS virtual_log_24h (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            open_time           TEXT,
            window_end          TEXT,
            close_time          TEXT,
            close_reason        TEXT,
            symbol              TEXT,
            side                TEXT,
            change_pct          REAL,
            market_cap_usd      TEXT,
            circulating_supply  TEXT,
            has_mcap            INTEGER,
            btc_change_pct      REAL,
            symbol_funding_rate REAL,
            oi_change_pct       REAL,
            long_short_ratio    REAL,
            entry_price         REAL,
            close_price         REAL,
            unrealized_pnl      REAL,
            roe_pct             REAL
        );
        CREATE INDEX IF NOT EXISTS idx_virtual_log_24h_open_time ON virtual_log_24h(open_time);
        CREATE INDEX IF NOT EXISTS idx_virtual_log_24h_window_end ON virtual_log_24h(window_end);

        CREATE TABLE IF NOT EXISTS virtual_detail_24h (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            time            TEXT,
            log_id          INTEGER,
            symbol          TEXT,
            side            TEXT,
            entry_price     REAL,
            mark_price      REAL,
            unrealized_pnl  REAL,
            roe_pct         REAL,
            is_post_close   INTEGER
        );
        CREATE INDEX IF NOT EXISTS idx_virtual_detail_24h_time ON virtual_detail_24h(time);
        CREATE INDEX IF NOT EXISTS idx_virtual_detail_24h_log_id ON virtual_detail_24h(log_id);

        -- 4h 周期实盘开仓记录（精简版，仅必要字段，全部等成交后回填）
        -- open_anchor 是周期 :30 整点（如 "2026-05-28 04:30:00"），同一批次稳定一致
        CREATE TABLE IF NOT EXISTS open_log_4h (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            open_anchor         TEXT,
            open_time           TEXT,
            close_time          TEXT,
            symbol              TEXT,
            side                TEXT,
            entry_price         REAL,
            close_price         REAL,
            position_amt        REAL,
            leverage            INTEGER,
            unrealized_pnl      REAL,
            roe_pct             REAL,
            open_commission     REAL,
            close_commission    REAL,
            funding_fee         REAL,
            close_reason        TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_open_log_4h_open_time ON open_log_4h(open_time);
        CREATE INDEX IF NOT EXISTS idx_open_log_4h_symbol ON open_log_4h(symbol);
        -- idx_open_log_4h_anchor 移到 ALTER 之后建（兼容旧库还没 open_anchor 列）

        -- 8h 周期实盘开仓记录（结构同 open_log_4h）
        -- batch = (open_anchor, side)：同一时刻同一方向开的一组仓位，独立算浮盈/独立 +10u 触发
        CREATE TABLE IF NOT EXISTS open_log_8h (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            open_anchor         TEXT,
            open_time           TEXT,
            close_time          TEXT,
            symbol              TEXT,
            side                TEXT,
            entry_price         REAL,
            close_price         REAL,
            position_amt        REAL,
            leverage            INTEGER,
            unrealized_pnl      REAL,
            roe_pct             REAL,
            open_commission     REAL,
            close_commission    REAL,
            funding_fee         REAL,
            close_reason        TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_open_log_8h_open_time ON open_log_8h(open_time);
        CREATE INDEX IF NOT EXISTS idx_open_log_8h_anchor ON open_log_8h(open_anchor);
        CREATE INDEX IF NOT EXISTS idx_open_log_8h_symbol ON open_log_8h(symbol);

        -- 24h 周期实盘开仓记录（子账号，结构同 open_log_8h，独立表以隔离监控/平仓）
        CREATE TABLE IF NOT EXISTS open_log_24h (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            open_anchor         TEXT,
            open_time           TEXT,
            close_time          TEXT,
            symbol              TEXT,
            side                TEXT,
            entry_price         REAL,
            close_price         REAL,
            position_amt        REAL,
            leverage            INTEGER,
            unrealized_pnl      REAL,
            roe_pct             REAL,
            open_commission     REAL,
            close_commission    REAL,
            funding_fee         REAL,
            close_reason        TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_open_log_24h_open_time ON open_log_24h(open_time);
        CREATE INDEX IF NOT EXISTS idx_open_log_24h_anchor ON open_log_24h(open_anchor);
        CREATE INDEX IF NOT EXISTS idx_open_log_24h_symbol ON open_log_24h(symbol);

        -- 策略开关（自动开单 real_* / 组内止损 stoploss_*；缺行时按 db.SWITCH_DEFAULTS 取默认）
        CREATE TABLE IF NOT EXISTS strategy_switch (
            key         TEXT PRIMARY KEY,
            enabled     INTEGER NOT NULL DEFAULT 1,
            updated_at  TEXT
        );

        -- 策略数值参数（看板可调；含义、默认值与上下限见各策略的参数模块，如 real_24h_params.py）
        CREATE TABLE IF NOT EXISTS strategy_param (
            key         TEXT PRIMARY KEY,
            value       INTEGER NOT NULL,
            updated_at  TEXT
        );

        -- 24h 实盘「BTC 过滤」每日记录（每个开仓周期一行，读写见 btc_filter_log.py）
        CREATE TABLE IF NOT EXISTS btc_filter_log_24h (
            open_anchor TEXT PRIMARY KEY,
            btc_pct     REAL,               -- 开仓时 BTC 24h 涨跌（%）；NULL = 没取到
            threshold   REAL,               -- 当时的门槛（%）
            enabled     INTEGER NOT NULL,   -- 当时开关是否打开
            blocked     INTEGER NOT NULL,   -- 1 = 被这个条件拦下，没开仓
            size_mult   INTEGER,            -- 当时的仓位倍数（推算用）
            updated_at  TEXT,
            est_gross   REAL,               -- 以下仅被拦下的才有（U）：推算如果开了的毛利
            est_fee     REAL,               -- 手续费（负数）
            est_funding REAL,               -- 资金费（正=收入，负=支出）
            est_pnl     REAL,               -- 净盈亏 = 毛利 + 手续费 + 资金费
            est_reason  TEXT                -- 止盈 / 止损 / 到点平
        );

        -- 一键平仓请求标志（看板下指令 → 对应交易进程循环里取走并执行，reason=一键平仓）
        CREATE TABLE IF NOT EXISTS force_close_flag (
            key          TEXT PRIMARY KEY,   -- real_8h / real_24h
            requested_at TEXT
        );

        -- 模拟盘组级汇总（物化，增量维护；每个 窗口×开仓时段×方向 一行，收尾即写死）
        -- 供模拟盘页“求和 + 分页”直接读，避免每次在订单大表 + detail 巨表上重算
        CREATE TABLE IF NOT EXISTS virtual_group_summary (
            window          TEXT,
            open_time       TEXT,
            side            TEXT,
            window_end      TEXT,
            n_orders        INTEGER,
            n_hit           INTEGER,
            n_timed         INTEGER,
            sum_pnl_actual  REAL,
            sum_pnl_if_held REAL,
            close_reason    TEXT,
            PRIMARY KEY (window, open_time, side)
        );
        CREATE INDEX IF NOT EXISTS idx_vgs_window_open ON virtual_group_summary(window, open_time);

        -- 每日汇总（实盘+虚拟盘各 side 的每日 PnL）
        CREATE TABLE IF NOT EXISTS daily_summary (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            date        TEXT,
            source      TEXT,
            side        TEXT,
            count       INTEGER,
            wins        INTEGER,
            total_pnl   REAL
        );
        CREATE INDEX IF NOT EXISTS idx_daily_summary_date ON daily_summary(date);

        -- BTC 趋势指标记录
        CREATE TABLE IF NOT EXISTS btc_indicator (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            time        TEXT,
            price       REAL,
            sma200      REAL,
            ema50       REAL,
            ema200      REAL,
            rsi_weekly  REAL,
            macd        REAL,
            macd_signal REAL,
            macd_histogram REAL,
            funding_rate REAL,
            fear_greed  INTEGER,
            fear_greed_label TEXT,
            signal      TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_btc_indicator_time ON btc_indicator(time);

        -- BTC 趋势信号交易记录
        CREATE TABLE IF NOT EXISTS btc_signal_log (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            open_time   TEXT,
            close_time  TEXT,
            side        TEXT,
            entry_price REAL,
            close_price REAL,
            signal_reason TEXT,
            unrealized_pnl REAL,
            roe_pct     REAL
        );

        -- 兼容升级：为已有表添加新字段（不存在时才加）
        """)

        # ALTER TABLE 不支持 IF NOT EXISTS，用 try 兼容
        try:
            conn.execute("ALTER TABLE open_log_24h ADD COLUMN size_mult INTEGER")   # 该组开仓时的仓位倍数
        except Exception:
            pass  # 字段已存在
        try:
            conn.execute("ALTER TABLE open_log ADD COLUMN close_reason TEXT")
        except Exception:
            pass  # 字段已存在
        try:
            conn.execute("ALTER TABLE open_log_4h ADD COLUMN open_anchor TEXT")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_open_log_4h_anchor ON open_log_4h(open_anchor)")
        except Exception:
            pass  # 字段已存在

        conn.executescript("""
        -- 索引：加速常用查询
        CREATE INDEX IF NOT EXISTS idx_open_log_symbol ON open_log(symbol);
        CREATE INDEX IF NOT EXISTS idx_open_log_open_time ON open_log(open_time);
        CREATE INDEX IF NOT EXISTS idx_positions_log_time ON positions_log(time);
        CREATE INDEX IF NOT EXISTS idx_positions_detail_time ON positions_detail(time);
        """)


# ── open_log 操作 ────────────────────────────────────────

def insert_open_log(rows: list[dict]):
    """批量插入开仓记录"""
    with get_conn() as conn:
        conn.executemany("""
            INSERT INTO open_log (open_time, close_time, symbol, side,
                change_pct, market_cap_usd, circulating_supply,
                btc_change_pct, symbol_funding_rate, oi_change_pct,
                long_short_ratio, open_commission,
                entry_price, close_price, position_amt,
                unrealized_pnl, roe_pct, leverage, close_commission)
            VALUES (:open_time, :close_time, :symbol, :side,
                :change_pct, :market_cap_usd, :circulating_supply,
                :btc_change_pct, :symbol_funding_rate, :oi_change_pct,
                :long_short_ratio, :open_commission,
                :entry_price, :close_price, :position_amt,
                :unrealized_pnl, :roe_pct, :leverage, :close_commission)
        """, rows)


def update_close_data(symbol: str, open_time: str, close_data: dict):
    """平仓时回填收益数据：匹配最早一条未平仓的同币种记录（FIFO），只更新传入的字段"""
    defaults = {
        "close_time": None, "entry_price": None, "close_price": None,
        "position_amt": None, "unrealized_pnl": None, "roe_pct": None,
        "leverage": None, "close_reason": None, "close_commission": None,
    }
    params = {**defaults, **close_data, "symbol": symbol}
    with get_conn() as conn:
        conn.execute("""
            UPDATE open_log SET
                close_time = COALESCE(:close_time, close_time),
                entry_price = COALESCE(:entry_price, entry_price),
                close_price = COALESCE(:close_price, close_price),
                position_amt = COALESCE(:position_amt, position_amt),
                unrealized_pnl = COALESCE(:unrealized_pnl, unrealized_pnl),
                roe_pct = COALESCE(:roe_pct, roe_pct),
                leverage = COALESCE(:leverage, leverage),
                close_reason = COALESCE(:close_reason, close_reason),
                close_commission = COALESCE(:close_commission, close_commission)
            WHERE id = (
                SELECT id FROM open_log
                WHERE symbol = :symbol AND (close_time IS NULL OR close_time = '')
                ORDER BY open_time ASC LIMIT 1
            )
        """, params)


def get_oldest_open_position(symbol: str) -> dict:
    """FIFO 取一条最早未平仓的同币记录（含 entry_price/amt/leverage/side），无则返回 None。
    供回填前算 pnl 用，与 update_close_data 的 FIFO 排序保持一致。"""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM open_log "
            "WHERE symbol = ? AND (close_time IS NULL OR close_time = '') "
            "      AND entry_price IS NOT NULL "
            "ORDER BY open_time ASC LIMIT 1",
            (symbol,)
        ).fetchone()
        return dict(row) if row else None


def patch_close_commissions(commissions: dict, today: str):
    """平仓后回填手续费"""
    with get_conn() as conn:
        for sym, comm in commissions.items():
            conn.execute("""
                UPDATE open_log SET close_commission = ?
                WHERE symbol = ? AND close_time LIKE ? AND close_commission IS NULL
            """, (comm, sym, f"{today}%"))


def get_open_log_all() -> list[dict]:
    """读取所有开仓记录"""
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM open_log ORDER BY id").fetchall()
        return [dict(r) for r in rows]


def delete_open_log(condition: str, params: tuple = ()):
    """按条件删除开仓记录"""
    with get_conn() as conn:
        cursor = conn.execute(f"DELETE FROM open_log WHERE {condition}", params)
        return cursor.rowcount


def get_open_log_unclosed() -> list[dict]:
    """读取所有未平仓记录"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM open_log WHERE close_time IS NULL OR close_time = '' ORDER BY id"
        ).fetchall()
        return [dict(r) for r in rows]


# ── batch_summary 操作 ───────────────────────────────────

def insert_batch_summary(row: dict):
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO batch_summary (close_time, long_count, long_pnl,
                short_count, short_pnl, total_pnl)
            VALUES (:close_time, :long_count, :long_pnl,
                :short_count, :short_pnl, :total_pnl)
        """, row)


# ── events_log 操作 ──────────────────────────────────────

def insert_event(event: str, detail: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO events_log (time, event, detail) VALUES (?, ?, ?)",
            (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), event, detail),
        )


# ── positions_log 操作 ───────────────────────────────────

def insert_positions_log(row: dict):
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO positions_log (time, balance_usdt, long_count, long_pnl,
                short_count, short_pnl, total_pnl, funding_fee)
            VALUES (:time, :balance_usdt, :long_count, :long_pnl,
                :short_count, :short_pnl, :total_pnl, :funding_fee)
        """, row)


def get_positions_log_all() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM positions_log ORDER BY id").fetchall()
        return [dict(r) for r in rows]


def get_positions_log_latest() -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM positions_log ORDER BY id DESC LIMIT 1").fetchone()
        return dict(row) if row else None


def get_positions_log_by_date(date: str) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM positions_log WHERE time LIKE ? ORDER BY id",
            (f"{date}%",)
        ).fetchall()
        return [dict(r) for r in rows]


# ── positions_detail 操作 ────────────────────────────────

def insert_positions_detail(rows: list[dict]):
    with get_conn() as conn:
        conn.executemany("""
            INSERT INTO positions_detail (time, symbol, side, entry_price,
                mark_price, position_amt, unrealized_pnl, roe_pct)
            VALUES (:time, :symbol, :side, :entry_price,
                :mark_price, :position_amt, :unrealized_pnl, :roe_pct)
        """, rows)


def get_positions_detail_all() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM positions_detail ORDER BY id").fetchall()
        return [dict(r) for r in rows]


def get_positions_detail_by_date(date: str) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM positions_detail WHERE time LIKE ? ORDER BY id",
            (f"{date}%",)
        ).fetchall()
        return [dict(r) for r in rows]


def get_positions_detail_by_time(time_str: str) -> list[dict]:
    """按精确时间点查询快照"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM positions_detail WHERE time = ? ORDER BY unrealized_pnl DESC",
            (time_str,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_positions_detail_dates() -> list[str]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT SUBSTR(time, 1, 10) as date FROM positions_detail ORDER BY date DESC"
        ).fetchall()
        return [r["date"] for r in rows]


def get_positions_detail_times(date: str) -> list[str]:
    """获取某天的所有快照时间点"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT time FROM positions_detail WHERE time LIKE ? ORDER BY time DESC",
            (f"{date}%",)
        ).fetchall()
        return [r["time"] for r in rows]


# ── virtual_log 操作 ─────────────────────────────────────

def insert_virtual_log(rows: list[dict]):
    with get_conn() as conn:
        conn.executemany("""
            INSERT INTO virtual_log (open_time, close_time, symbol, side,
                change_pct, market_cap_usd, circulating_supply, has_mcap,
                btc_change_pct, symbol_funding_rate, oi_change_pct, long_short_ratio,
                entry_price, close_price, unrealized_pnl, roe_pct)
            VALUES (:open_time, :close_time, :symbol, :side,
                :change_pct, :market_cap_usd, :circulating_supply, :has_mcap,
                :btc_change_pct, :symbol_funding_rate, :oi_change_pct, :long_short_ratio,
                :entry_price, :close_price, :unrealized_pnl, :roe_pct)
        """, rows)


def update_virtual_close(row_id: int, close_data: dict):
    """虚拟平仓：按 id 更新"""
    with get_conn() as conn:
        conn.execute("""
            UPDATE virtual_log SET
                close_time = :close_time,
                close_price = :close_price,
                unrealized_pnl = :unrealized_pnl,
                roe_pct = :roe_pct
            WHERE id = :id
        """, {**close_data, "id": row_id})


def get_virtual_log_all() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM virtual_log ORDER BY id").fetchall()
        return [dict(r) for r in rows]


def get_virtual_log_unclosed() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM virtual_log WHERE close_time IS NULL OR close_time = '' ORDER BY id"
        ).fetchall()
        return [dict(r) for r in rows]


# ── virtual_detail 操作 ───────────────────────────────────

def insert_virtual_detail(rows: list[dict]):
    with get_conn() as conn:
        conn.executemany("""
            INSERT INTO virtual_detail (time, symbol, side, entry_price,
                mark_price, unrealized_pnl, roe_pct)
            VALUES (:time, :symbol, :side, :entry_price,
                :mark_price, :unrealized_pnl, :roe_pct)
        """, rows)


def get_virtual_detail_all() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM virtual_detail ORDER BY id").fetchall()
        return [dict(r) for r in rows]


def get_virtual_detail_by_date(date: str) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM virtual_detail WHERE time LIKE ? ORDER BY id",
            (f"{date}%",)
        ).fetchall()
        return [dict(r) for r in rows]


def get_virtual_detail_by_time(time_str: str) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM virtual_detail WHERE time = ? ORDER BY side, unrealized_pnl DESC",
            (time_str,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_virtual_detail_dates() -> list[str]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT SUBSTR(time, 1, 10) as date FROM virtual_detail ORDER BY date DESC"
        ).fetchall()
        return [r["date"] for r in rows]


def get_virtual_detail_times(date: str) -> list[str]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT time FROM virtual_detail WHERE time LIKE ? ORDER BY time DESC",
            (f"{date}%",)
        ).fetchall()
        return [r["time"] for r in rows]


# ── open_log_4h 操作（4h 周期实盘）────────────────────────

def insert_open_log_4h(row: dict) -> int:
    """开仓 INSERT，返回新行 id（其他字段后续 update 回填）"""
    row = dict(row)
    row.setdefault("open_anchor", None)
    with get_conn() as conn:
        cur = conn.execute("""
            INSERT INTO open_log_4h (open_anchor, open_time, close_time, symbol, side, entry_price,
                close_price, position_amt, leverage, unrealized_pnl, roe_pct,
                open_commission, close_commission, funding_fee, close_reason)
            VALUES (:open_anchor, :open_time, :close_time, :symbol, :side, :entry_price,
                :close_price, :position_amt, :leverage, :unrealized_pnl, :roe_pct,
                :open_commission, :close_commission, :funding_fee, :close_reason)
        """, row)
        return cur.lastrowid


def update_open_log_4h(row_id: int, fields: dict):
    """部分字段 update（任意子集）"""
    if not fields:
        return
    cols = ", ".join(f"{k} = :{k}" for k in fields)
    with get_conn() as conn:
        conn.execute(f"UPDATE open_log_4h SET {cols} WHERE id = :id",
                     {**fields, "id": row_id})


def get_open_log_4h_unclosed() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM open_log_4h WHERE close_time IS NULL OR close_time = '' ORDER BY id"
        ).fetchall()
        return [dict(r) for r in rows]


def get_open_log_4h_all() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM open_log_4h ORDER BY id").fetchall()
        return [dict(r) for r in rows]


def get_open_log_4h_by_open_time(open_time: str) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM open_log_4h WHERE open_time LIKE ? ORDER BY id",
            (f"{open_time[:16]}%",)  # 容差到分钟
        ).fetchall()
        return [dict(r) for r in rows]


# ── open_log_8h 操作（8h 周期实盘，batch 隔离）──────────────

def insert_open_log_8h(row: dict) -> int:
    """开仓 INSERT，返回新行 id（其他字段后续 update 回填）"""
    row = dict(row)
    row.setdefault("open_anchor", None)
    with get_conn() as conn:
        cur = conn.execute("""
            INSERT INTO open_log_8h (open_anchor, open_time, close_time, symbol, side, entry_price,
                close_price, position_amt, leverage, unrealized_pnl, roe_pct,
                open_commission, close_commission, funding_fee, close_reason)
            VALUES (:open_anchor, :open_time, :close_time, :symbol, :side, :entry_price,
                :close_price, :position_amt, :leverage, :unrealized_pnl, :roe_pct,
                :open_commission, :close_commission, :funding_fee, :close_reason)
        """, row)
        return cur.lastrowid


def update_open_log_8h(row_id: int, fields: dict):
    if not fields:
        return
    cols = ", ".join(f"{k} = :{k}" for k in fields)
    with get_conn() as conn:
        conn.execute(f"UPDATE open_log_8h SET {cols} WHERE id = :id",
                     {**fields, "id": row_id})


def get_open_log_8h_unclosed() -> list[dict]:
    """所有未平仓行（close_time 为空）。按 (open_anchor, side) 分组即为各 batch。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM open_log_8h WHERE close_time IS NULL OR close_time = '' ORDER BY id"
        ).fetchall()
        return [dict(r) for r in rows]


def get_open_log_8h_all() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM open_log_8h ORDER BY id").fetchall()
        return [dict(r) for r in rows]


def get_open_log_8h_by_anchor_side(anchor_ts: str, side: str) -> list[dict]:
    """某个 batch（open_anchor + side）的所有行，容差到分钟。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM open_log_8h WHERE open_anchor LIKE ? AND side = ? ORDER BY id",
            (f"{anchor_ts[:16]}%", side)
        ).fetchall()
        return [dict(r) for r in rows]


def get_open_log_8h_pending_writeback() -> list[dict]:
    """已下平仓单（close_time 已置）但真实数值还没回填（unrealized_pnl 为空）的行，
    用于回填重试（userTrades 结算有延迟时）。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM open_log_8h WHERE close_time IS NOT NULL AND close_time != '' "
            "AND unrealized_pnl IS NULL ORDER BY id"
        ).fetchall()
        return [dict(r) for r in rows]


# ── open_log_24h 操作（24h 周期实盘，子账号，batch 隔离）──────────────
# 结构/语义与上面的 *_8h 完全一致，仅换表名 open_log_8h → open_log_24h。

def insert_open_log_24h(row: dict) -> int:
    """开仓 INSERT，返回新行 id（其他字段后续 update 回填）"""
    row = dict(row)
    row.setdefault("open_anchor", None)
    row.setdefault("size_mult", None)
    with get_conn() as conn:
        cur = conn.execute("""
            INSERT INTO open_log_24h (open_anchor, open_time, close_time, symbol, side, entry_price,
                close_price, position_amt, leverage, unrealized_pnl, roe_pct,
                open_commission, close_commission, funding_fee, close_reason, size_mult)
            VALUES (:open_anchor, :open_time, :close_time, :symbol, :side, :entry_price,
                :close_price, :position_amt, :leverage, :unrealized_pnl, :roe_pct,
                :open_commission, :close_commission, :funding_fee, :close_reason, :size_mult)
        """, row)
        return cur.lastrowid


def update_open_log_24h(row_id: int, fields: dict):
    if not fields:
        return
    cols = ", ".join(f"{k} = :{k}" for k in fields)
    with get_conn() as conn:
        conn.execute(f"UPDATE open_log_24h SET {cols} WHERE id = :id",
                     {**fields, "id": row_id})


def get_open_log_24h_unclosed() -> list[dict]:
    """所有未平仓行（close_time 为空）。按 (open_anchor, side) 分组即为各 batch。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM open_log_24h WHERE close_time IS NULL OR close_time = '' ORDER BY id"
        ).fetchall()
        return [dict(r) for r in rows]


def get_open_log_24h_all() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM open_log_24h ORDER BY id").fetchall()
        return [dict(r) for r in rows]


def get_open_log_24h_by_anchor_side(anchor_ts: str, side: str) -> list[dict]:
    """某个 batch（open_anchor + side）的所有行，容差到分钟。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM open_log_24h WHERE open_anchor LIKE ? AND side = ? ORDER BY id",
            (f"{anchor_ts[:16]}%", side)
        ).fetchall()
        return [dict(r) for r in rows]


def get_open_log_24h_pending_writeback() -> list[dict]:
    """已下平仓单（close_time 已置）但真实数值还没回填（unrealized_pnl 为空）的行，
    用于回填重试（userTrades 结算有延迟时）。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM open_log_24h WHERE close_time IS NOT NULL AND close_time != '' "
            "AND unrealized_pnl IS NULL ORDER BY id"
        ).fetchall()
        return [dict(r) for r in rows]


# ── strategy_switch 操作（各类开关；缺行时按 SWITCH_DEFAULTS 取默认）──────────────

# 开关默认值的唯一事实源：api（展示）与交易脚本（行为）都从这里取，避免两边各写一份漂移。
#   real_*     自动开单：默认开（不改变既有行为）
#   stoploss_* 组内止损：默认关（新功能，用户在看板打开才生效）
SWITCH_DEFAULTS = {
    "real_8h": True,
    "real_24h": True,
    "stoploss_8h": False,
    "stoploss_24h": False,
    "presettle_24h": False,   # 结算前平（仅 24h）：默认关
    "btcfilter_24h": False,   # BTC 过滤（仅 24h，BTC 跌时不开新仓）：默认关
}


def get_switch(key: str, default: bool = None) -> bool:
    """返回某开关状态；无记录时返回 default（未传则查 SWITCH_DEFAULTS，未知 key 默认关/fail-closed）。"""
    if default is None:
        # 未知 key 一律 fail-closed（False）：任何一侧的 key 笔误都不应悄悄“武装”止损或放行开仓
        default = SWITCH_DEFAULTS.get(key, False)
    with get_conn() as conn:
        r = conn.execute("SELECT enabled FROM strategy_switch WHERE key = ?", (key,)).fetchone()
        return default if r is None else bool(r["enabled"])


def set_switch(key: str, enabled: bool):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO strategy_switch (key, enabled, updated_at) "
            "VALUES (?, ?, datetime('now','localtime')) "
            "ON CONFLICT(key) DO UPDATE SET enabled = excluded.enabled, updated_at = excluded.updated_at",
            (key, 1 if enabled else 0),
        )


def get_all_switches() -> dict:
    with get_conn() as conn:
        rows = conn.execute("SELECT key, enabled FROM strategy_switch").fetchall()
        return {r["key"]: bool(r["enabled"]) for r in rows}


# ── strategy_param 操作（看板可调的数值参数；校验由各策略参数模块负责）──────────────

def get_param(key: str):
    """返回参数值；没设置过返回 None。"""
    with get_conn() as conn:
        r = conn.execute("SELECT value FROM strategy_param WHERE key = ?", (key,)).fetchone()
        return None if r is None else r["value"]


def set_param(key: str, value: int):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO strategy_param (key, value, updated_at) VALUES (?, ?, datetime('now','localtime')) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (key, value),
        )


# ── force_close_flag（一键平仓请求，看板 set / 交易进程 pop）──────────────

def request_force_close(key: str):
    """看板下达一键平仓请求（幂等：重复点只刷新时间）。"""
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO force_close_flag (key, requested_at) VALUES (?, datetime('now','localtime')) "
            "ON CONFLICT(key) DO UPDATE SET requested_at = excluded.requested_at",
            (key,),
        )


def pop_force_close(key: str) -> bool:
    """交易进程取走请求：存在则删除并返回 True（原子取走，保证只执行一次）。"""
    with get_conn() as conn:
        r = conn.execute("SELECT 1 FROM force_close_flag WHERE key = ?", (key,)).fetchone()
        if r:
            conn.execute("DELETE FROM force_close_flag WHERE key = ?", (key,))
        return r is not None


def has_force_close(key: str) -> bool:
    """仅查询是否有待处理请求（不取走），供看板显示“处理中”。"""
    with get_conn() as conn:
        return conn.execute("SELECT 1 FROM force_close_flag WHERE key = ?", (key,)).fetchone() is not None


# ── virtual_group_summary（组级汇总，增量物化，供模拟盘页分页/求和）──────────────

def _virtual_group_held(conn, det_t, log_t, open_time, side, fallback):
    """一个组“走完窗口”值 = 该组最后一次快照的合计浮盈（detail 巨表查询，只在收尾时算一次）。"""
    r = conn.execute(
        f"""SELECT SUM(d.unrealized_pnl) AS s
            FROM {det_t} d JOIN {log_t} l ON d.log_id = l.id
            WHERE l.open_time = ? AND l.side = ?
            GROUP BY d.time ORDER BY d.time DESC LIMIT 1""",
        (open_time, side)
    ).fetchone()
    return r["s"] if r and r["s"] is not None else fallback


def refresh_virtual_summaries(window: str) -> int:
    """把已收尾（window_end 已过且组内全部平仓）但尚未汇总的组，增量写入 virtual_group_summary。
    返回新增组数。贵的 detail「走完窗口」查询每组只在此算一次，之后读汇总表即可。"""
    log_t = f"virtual_log_{window}"
    det_t = f"virtual_detail_{window}"
    timed = f"{window}_timed"
    with get_conn() as conn:
        done = {(r["open_time"], r["side"]) for r in conn.execute(
            "SELECT open_time, side FROM virtual_group_summary WHERE window = ?", (window,)
        ).fetchall()}
        cand = conn.execute(f"""
            SELECT open_time, side, MAX(window_end) AS window_end, COUNT(*) AS n_orders,
                   SUM(CASE WHEN close_reason = '组内+10u' THEN 1 ELSE 0 END) AS n_hit,
                   SUM(CASE WHEN close_reason = ? THEN 1 ELSE 0 END) AS n_timed,
                   SUM(unrealized_pnl) AS sum_actual,
                   MAX(close_reason) AS close_reason,
                   SUM(CASE WHEN close_time IS NULL OR close_time = '' THEN 1 ELSE 0 END) AS n_open
            FROM {log_t}
            WHERE window_end IS NOT NULL AND window_end != ''
              AND window_end <= datetime('now','localtime')
            GROUP BY open_time, side
        """, (timed,)).fetchall()
        new_rows = []
        for g in cand:
            if (g["open_time"], g["side"]) in done:
                continue
            if g["n_open"] and g["n_open"] > 0:
                continue  # 收尾延迟，下轮再补
            if g["n_hit"] and g["n_hit"] > 0:
                held = _virtual_group_held(conn, det_t, log_t, g["open_time"], g["side"], g["sum_actual"])
            else:
                held = g["sum_actual"]   # 全定时平：实际就是走完窗口
            new_rows.append((window, g["open_time"], g["side"], g["window_end"],
                             g["n_orders"], g["n_hit"], g["n_timed"],
                             g["sum_actual"], held, g["close_reason"]))
        if new_rows:
            conn.executemany("""
                INSERT OR REPLACE INTO virtual_group_summary
                (window, open_time, side, window_end, n_orders, n_hit, n_timed,
                 sum_pnl_actual, sum_pnl_if_held, close_reason)
                VALUES (?,?,?,?,?,?,?,?,?,?)
            """, new_rows)
        return len(new_rows)


def get_virtual_summary_totals(window: str, time: str = None) -> list:
    """各方向累计（读汇总表，瞬间）：n_groups / 实际 / 走完窗口 / +10u组 / 定平组。"""
    where = "WHERE window = ?"
    params = [window]
    if time:
        where += " AND substr(open_time, 12, 5) = ?"
        params.append(time)
    with get_conn() as conn:
        rows = conn.execute(f"""
            SELECT side, COUNT(*) AS n_groups,
                   COALESCE(SUM(sum_pnl_actual), 0)  AS sum_actual,
                   COALESCE(SUM(sum_pnl_if_held), 0) AS sum_held,
                   SUM(CASE WHEN n_hit > 0 THEN 1 ELSE 0 END) AS n_hit_groups,
                   SUM(CASE WHEN n_hit = 0 AND n_timed > 0 THEN 1 ELSE 0 END) AS n_timed_groups
            FROM virtual_group_summary {where}
            GROUP BY side
        """, params).fetchall()
        return [dict(r) for r in rows]


def get_virtual_summary_page(window, side=None, time=None,
                             sort="open_time", order="desc", page=1, page_size=30):
    """分页读汇总表（已收尾组）。返回 (total, rows)。"""
    where = "WHERE window = ?"
    params = [window]
    if side:
        where += " AND side = ?"; params.append(side)
    if time:
        where += " AND substr(open_time, 12, 5) = ?"; params.append(time)
    sort_col = {"open_time": "open_time",
                "sum_pnl_actual": "sum_pnl_actual",
                "sum_pnl_if_held": "sum_pnl_if_held"}.get(sort, "open_time")
    order_dir = "ASC" if str(order).lower() == "asc" else "DESC"
    with get_conn() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) AS c FROM virtual_group_summary {where}", params
        ).fetchone()["c"]
        rows = conn.execute(f"""
            SELECT open_time, window_end, side, n_orders, n_hit, n_timed,
                   sum_pnl_actual, sum_pnl_if_held, close_reason
            FROM virtual_group_summary {where}
            ORDER BY {sort_col} {order_dir}, side
            LIMIT ? OFFSET ?
        """, params + [page_size, (page - 1) * page_size]).fetchall()
        return total, [dict(r) for r in rows]


def get_virtual_summary_times(window: str) -> list:
    """该窗口出现过的开仓时段（HH:MM）去重列表，供前端时段筛选下拉。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT substr(open_time, 12, 5) AS t FROM virtual_group_summary "
            "WHERE window = ? AND open_time IS NOT NULL AND open_time != '' ORDER BY t",
            (window,)
        ).fetchall()
        return [r["t"] for r in rows if r["t"]]


def get_virtual_inprogress(window: str, price_map: dict | None = None, calc_pnl=None) -> list:
    """进行中的组（window_end 未到），两类都返回，数量极少，实时算：
      ① 已整组提前平仓（+10u）——实际已定，「走完窗口」值仍在动；
      ② 仍有未平单（n_open > 0）——实际 = 已平部分 + 未平部分浮盈，「走完窗口」暂等于实际。
    未平单浮盈优先用 price_map（实时标记价）配合 calc_pnl(entry, mark, side) 现算；
    拿不到价时退回该单最近一次 5 分钟快照。每行带 n_open / live_source（mark|snapshot|None）/ live_time。"""
    log_t = f"virtual_log_{window}"
    det_t = f"virtual_detail_{window}"
    timed = f"{window}_timed"
    use_mark = bool(price_map) and calc_pnl is not None
    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        cand = conn.execute(f"""
            SELECT open_time, side, MAX(window_end) AS window_end, COUNT(*) AS n_orders,
                   SUM(CASE WHEN close_reason = '组内+10u' THEN 1 ELSE 0 END) AS n_hit,
                   SUM(CASE WHEN close_reason = ? THEN 1 ELSE 0 END) AS n_timed,
                   SUM(unrealized_pnl) AS sum_actual,
                   MAX(close_reason) AS close_reason,
                   SUM(CASE WHEN close_time IS NULL OR close_time = '' THEN 1 ELSE 0 END) AS n_open
            FROM {log_t}
            WHERE window_end IS NOT NULL AND window_end != ''
              AND window_end > datetime('now','localtime')
            GROUP BY open_time, side
        """, (timed,)).fetchall()
        # 未平单：按 (open_time, side) 归组，逐单算浮盈
        open_rows = conn.execute(f"""
            SELECT id, open_time, side, symbol, entry_price
            FROM {log_t}
            WHERE window_end IS NOT NULL AND window_end != ''
              AND window_end > datetime('now','localtime')
              AND (close_time IS NULL OR close_time = '')
        """).fetchall()
        open_by_group: dict[tuple, list] = {}
        for r in open_rows:
            open_by_group.setdefault((r["open_time"], r["side"]), []).append(r)

        out = []
        for g in cand:
            key = (g["open_time"], g["side"])
            n_open = g["n_open"] or 0
            if n_open == 0:
                held = _virtual_group_held(conn, det_t, log_t, g["open_time"], g["side"], g["sum_actual"])
                out.append({
                    "open_time": g["open_time"], "window_end": g["window_end"], "side": g["side"],
                    "n_orders": g["n_orders"], "n_hit": g["n_hit"], "n_timed": g["n_timed"],
                    "sum_pnl_actual": g["sum_actual"], "sum_pnl_if_held": held,
                    "close_reason": g["close_reason"],
                    "n_open": 0, "live_source": None, "live_time": None,
                })
                continue
            # ② 仍持仓：已平部分（sum_actual 只含已平单，未平单 unrealized_pnl 为 NULL）+ 未平浮盈
            floating = 0.0
            src = None
            live_time = None
            for r in open_by_group.get(key, []):
                entry = r["entry_price"]
                if entry is None:
                    continue
                mark = price_map.get(r["symbol"]) if use_mark else None
                if mark is not None:
                    pnl, _roe = calc_pnl(entry, mark, r["side"])
                    floating += pnl
                    src = src or "mark"
                    live_time = now_ts
                    continue
                snap = conn.execute(
                    f"SELECT unrealized_pnl, time FROM {det_t} WHERE log_id = ? ORDER BY time DESC LIMIT 1",
                    (r["id"],)
                ).fetchone()
                if snap and snap["unrealized_pnl"] is not None:
                    floating += snap["unrealized_pnl"]
                    if src != "mark":
                        src = "snapshot"
                        live_time = snap["time"] if live_time is None or snap["time"] < live_time else live_time
            actual = (g["sum_actual"] or 0.0) + floating
            out.append({
                "open_time": g["open_time"], "window_end": g["window_end"], "side": g["side"],
                "n_orders": g["n_orders"], "n_hit": g["n_hit"], "n_timed": g["n_timed"],
                "sum_pnl_actual": actual, "sum_pnl_if_held": actual,
                "close_reason": g["close_reason"],
                "n_open": n_open, "live_source": src, "live_time": live_time,
            })
        return out


# ── virtual_log_{4h,8h,12h} / virtual_detail_{4h,8h,12h} 通用操作 ─────────────

_ALLOWED_WINDOWS = {"4h", "8h", "12h", "24h"}


def _ensure_window(window: str):
    if window not in _ALLOWED_WINDOWS:
        raise ValueError(f"unsupported window: {window!r}")


def insert_virtual_log_window(window: str, rows: list[dict]) -> list[int]:
    _ensure_window(window)
    table = f"virtual_log_{window}"
    ids = []
    with get_conn() as conn:
        cur = conn.cursor()
        for row in rows:
            cur.execute(f"""
                INSERT INTO {table} (open_time, window_end, close_time, close_reason,
                    symbol, side, change_pct, market_cap_usd, circulating_supply, has_mcap,
                    btc_change_pct, symbol_funding_rate, oi_change_pct, long_short_ratio,
                    entry_price, close_price, unrealized_pnl, roe_pct)
                VALUES (:open_time, :window_end, :close_time, :close_reason,
                    :symbol, :side, :change_pct, :market_cap_usd, :circulating_supply, :has_mcap,
                    :btc_change_pct, :symbol_funding_rate, :oi_change_pct, :long_short_ratio,
                    :entry_price, :close_price, :unrealized_pnl, :roe_pct)
            """, row)
            ids.append(cur.lastrowid)
    return ids


def update_virtual_close_window(window: str, row_id: int, close_data: dict):
    _ensure_window(window)
    table = f"virtual_log_{window}"
    with get_conn() as conn:
        conn.execute(f"""
            UPDATE {table} SET
                close_time = :close_time,
                close_price = :close_price,
                unrealized_pnl = :unrealized_pnl,
                roe_pct = :roe_pct,
                close_reason = :close_reason
            WHERE id = :id
        """, {**close_data, "id": row_id})


def get_virtual_log_window_active(window: str, now_ts: str) -> list[dict]:
    _ensure_window(window)
    table = f"virtual_log_{window}"
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM {table} WHERE window_end > ? ORDER BY id",
            (now_ts,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_virtual_log_window_to_settle(window: str, now_ts: str) -> list[dict]:
    _ensure_window(window)
    table = f"virtual_log_{window}"
    with get_conn() as conn:
        rows = conn.execute(
            f"""SELECT * FROM {table}
                WHERE (close_time IS NULL OR close_time = '')
                  AND window_end <= ?
                ORDER BY id""",
            (now_ts,)
        ).fetchall()
        return [dict(r) for r in rows]


def insert_virtual_detail_window(window: str, rows: list[dict]):
    _ensure_window(window)
    table = f"virtual_detail_{window}"
    with get_conn() as conn:
        conn.executemany(f"""
            INSERT INTO {table} (time, log_id, symbol, side, entry_price,
                mark_price, unrealized_pnl, roe_pct, is_post_close)
            VALUES (:time, :log_id, :symbol, :side, :entry_price,
                :mark_price, :unrealized_pnl, :roe_pct, :is_post_close)
        """, rows)


# ── virtual_log_4h / virtual_detail_4h 兼容旧 API ─────────────

def insert_virtual_log_4h(rows: list[dict]) -> list[int]:
    """批量插入 4h 虚拟开仓，返回插入后的 id 列表（与输入顺序对应）"""
    ids = []
    with get_conn() as conn:
        cur = conn.cursor()
        for row in rows:
            cur.execute("""
                INSERT INTO virtual_log_4h (open_time, window_end, close_time, close_reason,
                    symbol, side, change_pct, market_cap_usd, circulating_supply, has_mcap,
                    btc_change_pct, symbol_funding_rate, oi_change_pct, long_short_ratio,
                    entry_price, close_price, unrealized_pnl, roe_pct)
                VALUES (:open_time, :window_end, :close_time, :close_reason,
                    :symbol, :side, :change_pct, :market_cap_usd, :circulating_supply, :has_mcap,
                    :btc_change_pct, :symbol_funding_rate, :oi_change_pct, :long_short_ratio,
                    :entry_price, :close_price, :unrealized_pnl, :roe_pct)
            """, row)
            ids.append(cur.lastrowid)
    return ids


def update_virtual_close_4h(row_id: int, close_data: dict):
    """4h 虚拟平仓：按 id 更新（含 close_reason）"""
    with get_conn() as conn:
        conn.execute("""
            UPDATE virtual_log_4h SET
                close_time = :close_time,
                close_price = :close_price,
                unrealized_pnl = :unrealized_pnl,
                roe_pct = :roe_pct,
                close_reason = :close_reason
            WHERE id = :id
        """, {**close_data, "id": row_id})


def get_virtual_log_4h_active(now_ts: str) -> list[dict]:
    """获取所有"窗口仍在进行中"的 4h 虚拟开仓（包括已组内平仓但 window_end 未到的）"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM virtual_log_4h WHERE window_end > ? ORDER BY id",
            (now_ts,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_virtual_log_4h_to_settle(now_ts: str) -> list[dict]:
    """到 window_end 仍未平仓的，需要做 4h 定时平仓"""
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT * FROM virtual_log_4h
               WHERE (close_time IS NULL OR close_time = '')
                 AND window_end <= ?
               ORDER BY id""",
            (now_ts,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_virtual_log_4h_open_unclosed(open_time: str, side: str) -> list[dict]:
    """同一 open_time + side 下还未平仓的（用于组内 +10u 一起平）"""
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT * FROM virtual_log_4h
               WHERE open_time = ? AND side = ?
                 AND (close_time IS NULL OR close_time = '')
               ORDER BY id""",
            (open_time, side)
        ).fetchall()
        return [dict(r) for r in rows]


def insert_virtual_detail_4h(rows: list[dict]):
    with get_conn() as conn:
        conn.executemany("""
            INSERT INTO virtual_detail_4h (time, log_id, symbol, side, entry_price,
                mark_price, unrealized_pnl, roe_pct, is_post_close)
            VALUES (:time, :log_id, :symbol, :side, :entry_price,
                :mark_price, :unrealized_pnl, :roe_pct, :is_post_close)
        """, rows)


def backup_tables(suffix: str = "bak_0407"):
    """备份 open_log / virtual_log / virtual_detail 表，然后重建空表"""
    with get_conn() as conn:
        for table in ("open_log", "virtual_log", "virtual_detail", "positions_log", "positions_detail"):
            bak = f"{table}_{suffix}"
            exists = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (bak,)
            ).fetchone()
            if exists:
                print(f"  备份表 {bak} 已存在，跳过")
                continue
            conn.execute(f"ALTER TABLE {table} RENAME TO {bak}")
            print(f"  {table} → {bak}")
        # 重建空表
        init_db()
        print("  已重建空表")


# ── daily_summary 操作 ─────────────────────────────────

def insert_daily_summary(rows: list[dict]):
    """批量插入每日汇总"""
    with get_conn() as conn:
        conn.executemany("""
            INSERT INTO daily_summary (date, source, side, count, wins, total_pnl)
            VALUES (:date, :source, :side, :count, :wins, :total_pnl)
        """, rows)


def get_daily_summary_all(days: int = None) -> list[dict]:
    """聚合查询每日汇总。若传 days，仅返回最近 N 个有数据的日期。
    使用 GROUP BY 兜底同一 (date,source,side) 多次写入产生的重复行。"""
    with get_conn() as conn:
        if days:
            sql = """
                SELECT date, source, side,
                       SUM(count)     AS count,
                       SUM(wins)      AS wins,
                       SUM(total_pnl) AS total_pnl
                FROM daily_summary
                WHERE date IN (SELECT DISTINCT date FROM daily_summary ORDER BY date DESC LIMIT ?)
                GROUP BY date, source, side
                ORDER BY date DESC, source, side
            """
            rows = conn.execute(sql, (days,)).fetchall()
        else:
            sql = """
                SELECT date, source, side,
                       SUM(count)     AS count,
                       SUM(wins)      AS wins,
                       SUM(total_pnl) AS total_pnl
                FROM daily_summary
                GROUP BY date, source, side
                ORDER BY date DESC, source, side
            """
            rows = conn.execute(sql).fetchall()
        return [dict(r) for r in rows]


# ── btc_indicator 操作 ─────────────────────────────────

def insert_btc_indicator(row: dict):
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO btc_indicator (time, price, sma200, ema50, ema200,
                                       rsi_weekly, macd, macd_signal, macd_histogram,
                                       funding_rate, fear_greed, fear_greed_label, signal)
            VALUES (:time, :price, :sma200, :ema50, :ema200,
                    :rsi_weekly, :macd, :macd_signal, :macd_histogram,
                    :funding_rate, :fear_greed, :fear_greed_label, :signal)
        """, row)


def get_btc_indicators(limit: int = 200) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM btc_indicator ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


# ── btc_signal_log 操作 ───────────────────────────────

def insert_btc_signal(row: dict):
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO btc_signal_log (open_time, close_time, side, entry_price,
                                        close_price, signal_reason, unrealized_pnl, roe_pct)
            VALUES (:open_time, :close_time, :side, :entry_price,
                    :close_price, :signal_reason, :unrealized_pnl, :roe_pct)
        """, row)


def get_btc_signal_unclosed() -> dict:
    """获取当前未平仓的 BTC 信号单，没有则返回 None"""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM btc_signal_log WHERE close_time IS NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row else None


def update_btc_signal_close(row_id: int, close_data: dict):
    with get_conn() as conn:
        conn.execute("""
            UPDATE btc_signal_log SET
                close_time = :close_time,
                close_price = :close_price,
                unrealized_pnl = :unrealized_pnl,
                roe_pct = :roe_pct
            WHERE id = :id
        """, {**close_data, "id": row_id})


def get_btc_signal_log_all() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM btc_signal_log ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]


# 启动时自动建表
init_db()
