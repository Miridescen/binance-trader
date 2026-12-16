"""24h 实盘「BTC 过滤」每日记录：每个开仓周期一行，供后续研究这个条件到底有没有用。

  - 交易进程在 00:30 判定时写入（开关关着也写，这样能看到“如果开着会不会拦”）；写失败只打日志，不影响开仓。
  - 被拦下没开的日子，用同一时刻 24h 模拟盘记录的币价，按实盘的止盈/止损线推算“如果开了会怎样”。
    推算是净盈亏：毛利 + 手续费（按实盘平均费率）+ 资金费（币安真实历史费率）。不含滑点，并假设组内止损是开的。
"""
from __future__ import annotations
from datetime import datetime, timedelta
import logging
import db
from binance_client import public_get
from real_24h_params import risk_lines

SIDE = "跌幅榜-空（无过滤）"     # 与实盘同一选币逻辑的模拟盘组
UNIT_NOTIONAL = 30               # 模拟盘每单名义 = 1 倍仓位
HOLD = timedelta(hours=23, minutes=26)   # 00:30 → 23:56（实盘市价兜底时刻）
# 手续费率：124 组 24h 实盘（2026-08-14→12-15）的实际平均值
FEE_OPEN         = 0.00032   # 开仓（限价为主，少量市价补）
FEE_CLOSE_MARKET = 0.00050   # 止盈 / 止损：市价平
FEE_CLOSE_TIMED  = 0.00033   # 到点平：限价为主，市价兜底
log = logging.getLogger(__name__)
FMT = "%Y-%m-%d %H:%M:%S"


def record(anchor_ts: str, btc_pct: float | None, threshold: float, enabled: bool, blocked: bool, size_mult: int):
    """同一周期重复判定（取行情重试、窗口内切开关）以最后一次为准。"""
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO btc_filter_log_24h (open_anchor, btc_pct, threshold, enabled, blocked, size_mult, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, datetime('now','localtime')) "
            "ON CONFLICT(open_anchor) DO UPDATE SET btc_pct=excluded.btc_pct, threshold=excluded.threshold, "
            "enabled=excluded.enabled, blocked=excluded.blocked, size_mult=excluded.size_mult, updated_at=excluded.updated_at",
            (anchor_ts, btc_pct, threshold, int(enabled), int(blocked), size_mult),
        )


def _funding(symbol: str, start: datetime, end: datetime) -> list[dict]:
    """币安公开的历史资金费结算记录（真实费率），[start, end] 区间。"""
    return public_get("/fapi/v1/fundingRate", {
        "symbol": symbol, "limit": 1000,
        "startTime": int(start.timestamp() * 1000), "endTime": int(end.timestamp() * 1000),
    })


def estimate(anchor_ts: str, size_mult: int) -> dict | None:
    """推算这一组如果开了的净盈亏；模拟盘没有数据返回 None，取资金费失败则抛错（调用方下次再算）。"""
    start = datetime.strptime(anchor_ts, FMT)
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT d.time, d.log_id, l.symbol, d.entry_price, d.mark_price FROM virtual_log_24h l "
            "JOIN virtual_detail_24h d ON d.log_id = l.id "
            "WHERE l.open_time = ? AND l.side = ? AND d.time <= ? ORDER BY d.time",
            (anchor_ts, SIDE, (start + HOLD).strftime(FMT)),
        ).fetchall()
    if not rows:
        return None
    tp, sl = risk_lines(size_mult)
    notional = UNIT_NOTIONAL * size_mult
    legs, i, reason = {}, 0, "到点平"
    while i < len(rows):
        t = rows[i]["time"]
        while i < len(rows) and rows[i]["time"] == t:   # 同一次快照的所有币一起更新
            legs[rows[i]["log_id"]] = rows[i]
            i += 1
        gross = sum((r["entry_price"] - r["mark_price"]) / r["entry_price"] * notional for r in legs.values())
        if gross >= tp or gross <= -sl:
            reason = "止盈" if gross >= tp else "止损"
            break
    closed_at = datetime.strptime(t, FMT)
    close_rate = FEE_CLOSE_TIMED if reason == "到点平" else FEE_CLOSE_MARKET
    fee = funding = 0.0
    for r in legs.values():
        qty = notional / r["entry_price"]
        fee -= notional * FEE_OPEN + qty * r["mark_price"] * close_rate
        for f in _funding(r["symbol"], start, closed_at):   # 做空：费率为正收钱，为负付钱
            funding += qty * float(f.get("markPrice") or r["entry_price"]) * float(f["fundingRate"])
    return {"est_gross": round(gross, 2), "est_fee": round(fee, 2), "est_funding": round(funding, 2),
            "est_pnl": round(gross + fee + funding, 2), "est_reason": reason}


def get_all(now: datetime | None = None) -> list[dict]:
    """全部记录，新的在前。被拦下且已过收盘时刻的，首次读取时推算一次并存下来。"""
    now = now or datetime.now()
    with db.get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM btc_filter_log_24h ORDER BY open_anchor DESC")]
    for r in rows:
        if not r["blocked"] or r["est_reason"] or now <= datetime.strptime(r["open_anchor"], FMT) + HOLD:
            continue
        try:
            est = estimate(r["open_anchor"], r["size_mult"])
        except Exception as e:
            log.warning(f"BTC 过滤记录：推算 {r['open_anchor']} 失败，下次读取再算：{e}")
            break
        if est:
            r.update(est)
            with db.get_conn() as conn:
                conn.execute("UPDATE btc_filter_log_24h SET est_gross=:est_gross, est_fee=:est_fee, est_funding=:est_funding, "
                             "est_pnl=:est_pnl, est_reason=:est_reason WHERE open_anchor=:open_anchor",
                             {**est, "open_anchor": r["open_anchor"]})
    return rows
