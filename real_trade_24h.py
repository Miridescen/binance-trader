"""
24h 周期实盘策略（子账号 · batch 隔离 + 组内提前止盈，仓位倍数看板可调）。

与 real_trade_8h.py 逻辑完全一致，仅周期/阈值/开仓时刻/数据表不同：
  - 每天 1 个开仓周期：00:30，持仓至次日 00:00 前（WINDOW_HOURS=23.5）
  - 方向：跌幅榜-空（无过滤）TOP10（复用 real_trade_4h.select_top10("跌幅榜")）
  - BTC 过滤（开关 BTCFILTER_KEY，默认关）：开仓时 BTC 24h 涨跌 ≤ -0.75% → 本周期不开新仓；已有持仓的监控/平仓不受影响
  - 杠杆 3x，每单保证金 10U × 倍数、名义 30U × 倍数。倍数看板可调（默认值、上下限与止盈/止损线的唯一定义在 real_24h_params.py），
    开仓时读一次并记入 open_log_24h.size_mult；中途改只影响下一组
  - 平仓（batch 隔离）：
      · 每个 batch =（open_anchor, side）一组 ~10 单，用 DB 记录的 entry_price + 实时标记价
        自行计算“合计浮盈”（税前，和虚拟盘 _calc_pnl 一致），互不干扰
      · 合计浮盈 ≥ 止盈线（+13U × 该组倍数，15 倍 = +195U）→ 整组立即市价平仓（close_reason 仍记为 组内+10u，作“组内提前止盈”类别标签）
      · 到窗口末（open_anchor+23.5h = 次日 00:00）仍没触发 → 定时平仓：23:52 起限价 ladder、23:56 市价兜底，
        赶在 00:00 资金费结算前清仓（限价 ladder + 市价兜底，close_reason 仍记 24h_timed）
      · 结算前平（开关 PRESETTLE_KEY，默认关）：0/8/16 点结算前 5 分钟，本次预测费率 ≤ -0.30%/8h 的腿不论盈亏单独市价平（close_reason=结算前平）
      · 组内止损（开关 STOPLOSS_KEY，默认关）：合计浮盈 ≤ 止损线（−26U × 该组倍数，15 倍 = −390U）→ 整组立即市价平（close_reason=止损）
  - 数据：open_log_24h 表（独立于 8h，避免 8h 进程误管 24h 仓），成交后回填真实 commission / funding_fee

账户隔离：
  - 本进程用子账号密钥。systemd 服务通过 EnvironmentFile=/root/binance-trader/.env.sub24h
    注入 BINANCE_API_KEY/SECRET；binance_client 的 load_dotenv(override=False) 不会覆盖
    已存在的环境变量，故本进程走子账号，其余服务照旧走 .env 主账号。

安全开关：
  - 环境变量 REAL_24H_LIVE=1 才会真正下单。未设置时为“观察模式”：
    照常选币 / 打印将要下的单 / 到点计算浮盈，但不下真单、不写库。
    用于上线前在服务器上核对选股与时间调度（并核实读到的是子账号余额）。
"""
from __future__ import annotations
import os
import time
import logging
from datetime import datetime, timedelta

from binance_client import (
    auth_get, auth_post, get_exchange_info, get_mark_price, get_all_mark_prices, get_all_funding_rates,
    get_btc_change_pct,
)
# 复用 4h 实盘里已经过实盘验证的下单/撤单/精度/选币原语
from real_trade_4h import (
    select_top10, set_leverage,
    place_open_limit, place_open_market,
    place_close_limit, place_close_market,
    get_order, cancel_order, cancel_all_orders,
    query_funding,
    floor_to_step, fmt,
    LEVERAGE, MARGIN_PER_POS, TOP_N,
    ATTEMPT_INTERVAL_SEC, MAX_LIMIT_ATTEMPTS,
)

import db
import btc_filter_log
from real_24h_params import get_size_mult, batch_size_mult, risk_lines

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("real_24h")

LIVE = os.environ.get("REAL_24H_LIVE") == "1"

SWITCH_KEY   = "real_24h"      # 自动开单开关标识（看板可切换；关闭仅跳过开新仓，监控/平仓照常）
STOPLOSS_KEY = "stoploss_24h"  # 组内止损开关标识（看板可切换；默认关，见 db.SWITCH_DEFAULTS）
PRESETTLE_KEY = "presettle_24h" # 结算前平开关标识（看板可切换；默认关）：结算点前 5 分钟，预测费率 ≤ PRESETTLE_RATE 的腿单独市价平
BTCFILTER_KEY = "btcfilter_24h" # BTC 过滤开关标识（看板可切换；默认关）：开仓时 BTC 24h 涨跌 ≤ BTC_FILTER_PCT 则本周期不开新仓

# ── 策略参数 ──
WINDOW_HOURS      = 23.5                 # 窗口末=次日 00:00（原 24h→00:30）：定时平在 00:00 资金费结算前完成（A，见 CHANGELOG 2026-10-28）
_last_sl_on       = None                # 止损开关上一次读到的状态，仅用于在切换时打一条日志
PRESETTLE_RATE    = -0.30               # 结算前平阈值：该币本次预测资金费率 ≤ -0.30%/8h（回测 24h：≤-0.30% 且不论盈亏为最优，见 CHANGELOG）
PRESETTLE_LEAD_MIN = 5                  # 结算点（北京 0/8/16 点整）前 N 分钟内检查
_last_ps_on       = None                # 结算前平开关上一次状态，切换时打一条日志
_presettle_done   = set()               # (结算点, 行id) 已处理：每腿每个结算点只尝试一次
BTC_FILTER_PCT    = -0.75               # BTC 过滤阈值（%）：开仓时 BTC 24h 涨跌 ≤ 此值 → 本周期不开（依据见 CHANGELOG 2026-12-16）
_btc_skipped_anchor = None              # 已被 BTC 过滤判定跳过的周期：同一周期只判一次，避免窗口内 BTC 反弹又开出来
OPEN_HOURS        = (0,)                 # 开仓整点：每天 00:30
OPEN_MINUTE       = 30
OPEN_WINDOW_MIN   = 5                     # 开仓滑动窗口（幂等）
CLOSE_PREP_MIN    = 8                     # 窗口末前 N 分钟开始挂限价平（23:52）
CLOSE_MARKET_MIN  = 4                     # 窗口末前 N 分钟市价兜底（23:56；结算以 00:00:00 持仓为准，留足余量）
CHECK_INTERVAL    = 30                    # 主循环 / 监控节奏（秒）
SETTLE_DELAY_SEC  = 12                    # 平仓后等几秒再查账单回填

# 开的方向（后续加方向只在此追加，batch 天然隔离）
# (side_label, board_keyword)
DIRECTIONS = [
    ("跌幅榜-空（无过滤）", "跌幅榜"),
]


# ── 开仓 ──

def btc_filter_blocks(anchor_ts: str) -> bool:
    """BTC 过滤：返回 True 表示现在不开仓。只拦开新仓，不影响监控/平仓。
    - 开关关 → 不拦，但照样记一行（便于研究“如果开着会不会拦”）。
    - BTC 24h 涨跌 ≤ BTC_FILTER_PCT → 拦下，且本周期后续不再重判。
    - 取不到 BTC 行情 → 先不开，开仓窗口内每轮重试；整个窗口都取不到则本周期不开。"""
    global _btc_skipped_anchor
    on = db.get_switch(BTCFILTER_KEY)
    if on and _btc_skipped_anchor == anchor_ts:
        return True
    try:
        pct = get_btc_change_pct()
    except Exception as e:
        pct = None
        log.warning(f"[BTC 过滤] {anchor_ts} 取 BTC 24h 涨跌失败（开关{'开，暂不开仓，窗口内重试' if on else '关，不影响开仓'}）：{e}")
    hit = pct is not None and pct <= BTC_FILTER_PCT
    blocked = on and (hit or pct is None)
    if on and hit:
        _btc_skipped_anchor = anchor_ts
        log.info(f"[BTC 过滤] BTC 24h {pct:+.2f}% ≤ {BTC_FILTER_PCT:.2f}% → {anchor_ts} 本周期跳过开仓（持仓监控/平仓照常）")
    elif pct is not None:
        log.info(f"[BTC 过滤] BTC 24h {pct:+.2f}%（门槛 {BTC_FILTER_PCT:.2f}%，开关{'开' if on else '关'}）→ 正常开仓")
    if LIVE:
        try:   # 记录只供研究，写不进去也不能影响开仓
            btc_filter_log.record(anchor_ts, pct, BTC_FILTER_PCT, on, blocked, get_size_mult())
        except Exception as e:
            log.error(f"[BTC 过滤] 写每日记录失败（不影响开仓）：{e}")
    return blocked


def insert_open_record_24h(symbol: str, side_label: str, order_id: int, anchor_ts: str, size_mult: int,
                           order: dict | None = None) -> int | None:
    """开仓成交后按实际成交数据 INSERT open_log_24h。
    order: 上层 ladder 已查过订单就直接传进来复用，避免二次查单碰上币安状态延迟
           （FILLED→NEW 的短暂不一致会导致漏记 → 隐形孤儿仓）。
    不再因 status 短暂返回非 FILLED 而放弃：只看是否有成交量。真没成交量的
    交给开仓周期结束时的 reconcile_open_batch 按实际持仓兜底补录。"""
    if order is None:
        try:
            order = get_order(symbol, order_id)
        except Exception as e:
            log.error(f"  {symbol}#{order_id} 查 order 失败：{e}")
            return None
    avg_price = float(order.get("avgPrice", 0) or 0)
    executed  = float(order.get("executedQty", 0) or 0)
    update_ms = int(order.get("updateTime", time.time() * 1000))
    if avg_price == 0 or executed == 0:
        log.warning(f"  {symbol}#{order_id} 暂无成交数据（status={order.get('status')}）→ 留待开仓后对账补录")
        return None
    open_time = datetime.fromtimestamp(update_ms / 1000).strftime("%Y-%m-%d %H:%M:%S")
    row = {
        "open_anchor": anchor_ts,
        "open_time": open_time, "close_time": None,
        "symbol": symbol, "side": side_label,
        "entry_price": avg_price, "close_price": None,
        "position_amt": executed, "leverage": LEVERAGE,
        "unrealized_pnl": None, "roe_pct": None,
        "open_commission": None, "close_commission": None,
        "funding_fee": None, "close_reason": None, "size_mult": size_mult,
    }
    new_id = db.insert_open_log_24h(row)
    log.info(f"  {symbol} INSERT open_log_24h#{new_id}: entry={avg_price} qty={executed} @ {open_time}")
    return new_id


def _symbol_position(symbol: str) -> tuple[float, float]:
    """返回 (持仓数量绝对值, 持仓均价)。无持仓返回 (0, 0)。"""
    try:
        positions = auth_get("/fapi/v2/positionRisk")
    except Exception as e:
        log.warning(f"  {symbol} 取持仓失败：{e}")
        return 0.0, 0.0
    for p in positions:
        if p["symbol"] == symbol and float(p["positionAmt"]) != 0:
            return abs(float(p["positionAmt"])), float(p["entryPrice"])
    return 0.0, 0.0


def insert_open_from_position(symbol: str, side_label: str, anchor_ts: str, size_mult: int) -> int | None:
    """按账户实际持仓入库（用于部分成交/兜底补齐后，保证 DB 记录=实际持仓）。
    open_time 用 anchor（周期 :30），保证回填账单时能覆盖窗口内全部成交。"""
    amt, entry = _symbol_position(symbol)
    if amt == 0 or entry == 0:
        log.warning(f"  {symbol} 兜底后仍无持仓，不入库")
        return None
    row = {
        "open_anchor": anchor_ts,
        "open_time": anchor_ts, "close_time": None,
        "symbol": symbol, "side": side_label,
        "entry_price": entry, "close_price": None,
        "position_amt": amt, "leverage": LEVERAGE,
        "unrealized_pnl": None, "roe_pct": None,
        "open_commission": None, "close_commission": None,
        "funding_fee": None, "close_reason": None, "size_mult": size_mult,
    }
    new_id = db.insert_open_log_24h(row)
    log.info(f"  {symbol} INSERT open_log_24h#{new_id}（按实际持仓）: entry={entry} qty={amt}")
    return new_id


def run_open_cycle(anchor: datetime):
    """对每个方向开一批（batch）。限价 ladder + 市价兜底。阻塞执行。"""
    anchor_ts = anchor.strftime("%Y-%m-%d %H:%M:%S")
    size_mult = get_size_mult()   # 整个周期只读一次：本组所有单、补单、入库都用同一个倍数
    notional  = MARGIN_PER_POS * LEVERAGE * size_mult
    log.info(f"═══ 开仓周期开始 {anchor_ts}  LIVE={LIVE}  倍数 {size_mult}x（每单名义 {notional}U） ═══")

    _, symbol_info = get_exchange_info()

    # 逐方向拉 TOP10
    targets = []  # (symbol, side_label)
    for side_label, board in DIRECTIONS:
        tickers, _ = select_top10(board)
        for t in tickers:
            targets.append((t["symbol"], side_label))
        log.info(f"{side_label} TOP{len(tickers)}: {[t['symbol'] for t in tickers]}")

    if not LIVE:
        log.info(f"[观察模式] 将开 {len(targets)} 单（未真实下单、未写库）")
        for sym, side_label in targets:
            info = symbol_info.get(sym)
            log.info(f"  [dry] SELL {sym}  名义 {notional}U  ({side_label})")
        log.info(f"═══ 开仓周期结束 {anchor_ts}（观察模式） ═══\n")
        return

    # ── 限价首挂 ──
    pending = {}
    for sym, side_label in targets:
        info = symbol_info.get(sym)
        if not info:
            log.warning(f"  {sym} 无 info，跳过")
            continue
        if not set_leverage(sym):
            continue
        try:
            ref = get_mark_price(sym)
        except Exception as e:
            log.warning(f"  {sym} 取 mark 失败：{e}")
            continue
        res = place_open_limit(sym, info, ref, notional=notional)
        if res:
            res["side_label"] = side_label
            pending[sym] = res
        time.sleep(0.15)

    # ── 每 2 分钟换价（共 5 轮限价） ──
    for attempt in range(2, MAX_LIMIT_ATTEMPTS + 1):
        if not pending:
            break
        log.info(f"等待 {ATTEMPT_INTERVAL_SEC}s 进入第 {attempt} 轮开仓检查...")
        time.sleep(ATTEMPT_INTERVAL_SEC)
        try:
            price_map = get_all_mark_prices()
        except Exception:
            price_map = {}
        still = {}
        for sym, data in pending.items():
            try:
                order = get_order(sym, data["orderId"])
            except Exception as e:
                log.warning(f"  {sym} 查 order 异常：{e}")
                still[sym] = data
                continue
            status = order.get("status", "UNKNOWN")
            if status == "FILLED":
                log.info(f"  {sym} ✅ 已成交")
                insert_open_record_24h(sym, data["side_label"], data["orderId"], anchor_ts, size_mult, order=order)
                continue
            if status == "PARTIALLY_FILLED":
                still[sym] = data
                continue
            cancel_order(sym, data["orderId"])
            time.sleep(0.3)
            o2 = get_order(sym, data["orderId"])
            if o2.get("status") == "FILLED":
                insert_open_record_24h(sym, data["side_label"], data["orderId"], anchor_ts, size_mult, order=o2)
                continue
            ref = price_map.get(sym) or 0
            if not ref:
                try:
                    ref = get_mark_price(sym)
                except Exception:
                    continue
            new_res = place_open_limit(sym, data["info"], ref, notional=notional)
            if new_res:
                new_res["side_label"] = data["side_label"]
                still[sym] = new_res
            time.sleep(0.15)
        pending = still

    # ── 市价兜底：按目标补齐差额，再按实际持仓入库 ──
    if pending:
        log.warning(f"仍有 {len(pending)} 个未成交/部分成交，市价补齐")
        for sym, data in pending.items():
            info = data["info"]
            step = info["step_size"]
            cancel_order(sym, data["orderId"])   # 撤掉残留限价单
            time.sleep(0.3)
            cur, _ = _symbol_position(sym)        # 已成交的实际持仓（部分成交时 > 0）
            try:
                mark = get_mark_price(sym)
            except Exception:
                mark = 0
            target = floor_to_step(notional / mark, step) if mark else 0
            missing = floor_to_step(max(0.0, target - cur), step)
            if mark and missing > 0 and missing * mark >= info["min_notional"]:
                res = auth_post("/fapi/v1/order", {
                    "symbol": sym, "side": "SELL", "type": "MARKET",
                    "quantity": fmt(missing, step),
                })
                if "orderId" in res:
                    log.info(f"  {sym} 市价补 SELL × {fmt(missing, step)}（已有 {cur}，目标 {target}）")
                    time.sleep(1)
                else:
                    log.error(f"  {sym} 市价补单失败：{res.get('msg', res)}")
            elif cur > 0:
                log.info(f"  {sym} 已有持仓 {cur}，差额不足最小名义，按实际入库")
            # 按实际持仓入库（哪怕只成交了部分，也保证 DB=实际）
            insert_open_from_position(sym, data["side_label"], anchor_ts, size_mult)
            time.sleep(0.15)

    # ── 开仓后对账兜底：凡本批次开过、账户有仓但 DB 没记录的，按实际持仓补录 ──
    # 防止币安查单状态延迟(FILLED→NEW)导致的漏记 → 隐形孤儿仓（永远不会被平）。
    try:
        reconcile_open_batch(targets, anchor_ts, size_mult)
    except Exception as e:
        log.error(f"开仓后对账异常：{e}", exc_info=True)

    log.info(f"═══ 开仓周期结束 {anchor_ts} ═══\n")


def reconcile_open_batch(targets: list, anchor_ts: str, size_mult: int):
    """开仓周期结束后核对：本批次选中的每个 symbol，若账户有持仓但 DB 里本 anchor 没记录，
    就按账户实际持仓补录，确保 “交易所有仓 = DB 有记录”。"""
    try:
        positions = auth_get("/fapi/v2/positionRisk")
    except Exception as e:
        log.warning(f"开仓对账取持仓失败：{e}")
        return
    held = {p["symbol"] for p in positions if float(p["positionAmt"]) != 0}
    recorded = {}   # side_label -> 本 anchor 已入库的 symbol 集合
    for _, side_label in targets:
        if side_label not in recorded:
            recorded[side_label] = {r["symbol"] for r in db.get_open_log_24h_by_anchor_side(anchor_ts, side_label)}
    for sym, side_label in targets:
        if sym in held and sym not in recorded[side_label]:
            log.warning(f"  开仓对账：{sym} 账户有仓但本批次未入库 → 按实际持仓补录")
            insert_open_from_position(sym, side_label, anchor_ts, size_mult)


def _opened_already(anchor_ts: str, side_label: str) -> bool:
    return len(db.get_open_log_24h_by_anchor_side(anchor_ts, side_label)) > 0


# ── batch 浮盈 & 平仓 ──

def batch_pnl(brows: list[dict], price_map: dict) -> float | None:
    """用记录的 entry_price + 实时标记价算这一组的合计浮盈（税前，做空）。
    价格拉不全返回 None（这轮跳过，不误触发）。"""
    total = 0.0
    for r in brows:
        mark = price_map.get(r["symbol"])
        if not mark:
            return None
        entry = r["entry_price"]
        amt   = r["position_amt"]
        if not entry or not amt:
            continue
        total += (entry - float(mark)) * amt   # 做空：跌了赚
    return total


def _mark_provisional_close(brows: list[dict], reason: str):
    """下平仓单后立即打上临时 close_time，避免监控循环重复触发；真实数值随后回填。"""
    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for r in brows:
        db.update_open_log_24h(r["id"], {"close_time": now_ts, "close_reason": reason})


def close_batch_market(brows: list[dict], symbol_info: dict, reason: str):
    """整组立即市价平（+10U 触发）。只平本 batch 记录的数量（reduceOnly）。"""
    log.info(f"  整组市价平 {len(brows)} 单（{reason}）")
    for r in brows:
        sym = r["symbol"]; amt = r["position_amt"]; info = symbol_info.get(sym)
        if not info or not amt:
            continue
        place_close_market(sym, amt, info)
        time.sleep(0.2)


def close_batch_timed(brows: list[dict], symbol_info: dict, window_end: datetime):
    """窗口末定时平：限价 ladder 到 window_end-1min，再市价兜底。只处理本 batch。"""
    market_dt = window_end - timedelta(minutes=CLOSE_MARKET_MIN)
    pending = {}
    for r in brows:
        sym = r["symbol"]; amt = r["position_amt"]; info = symbol_info.get(sym)
        if not info or not amt:
            continue
        try:
            ref = get_mark_price(sym)
        except Exception as e:
            log.warning(f"  {sym} 取 mark 失败：{e}")
            continue
        res = place_close_limit(sym, amt, info, ref)
        if res:
            res["amt"] = amt
            pending[sym] = res
        time.sleep(0.15)

    attempt = 2
    while pending and datetime.now() < market_dt and attempt <= MAX_LIMIT_ATTEMPTS:
        sleep_sec = min(ATTEMPT_INTERVAL_SEC,
                        max(0, (market_dt - datetime.now()).total_seconds()))
        if sleep_sec > 0:
            time.sleep(sleep_sec)
        try:
            price_map = get_all_mark_prices()
        except Exception:
            price_map = {}
        still = {}
        for sym, data in pending.items():
            try:
                order = get_order(sym, data["orderId"])
            except Exception:
                still[sym] = data
                continue
            status = order.get("status", "UNKNOWN")
            if status == "FILLED":
                continue
            if status == "PARTIALLY_FILLED":
                still[sym] = data
                continue
            cancel_order(sym, data["orderId"])
            time.sleep(0.3)
            if get_order(sym, data["orderId"]).get("status") == "FILLED":
                continue
            ref = price_map.get(sym) or 0
            if not ref:
                try:
                    ref = get_mark_price(sym)
                except Exception:
                    continue
            new_res = place_close_limit(sym, data["amt"], data["info"], ref)
            if new_res:
                new_res["amt"] = data["amt"]
                still[sym] = new_res
            time.sleep(0.15)
        pending = still
        attempt += 1

    # 市价兜底：对本 batch 仍有仓的 symbol
    sleep_sec = max(0, (market_dt - datetime.now()).total_seconds())
    if sleep_sec > 0:
        time.sleep(sleep_sec)
    positions = auth_get("/fapi/v2/positionRisk")
    held = {p["symbol"]: float(p["positionAmt"]) for p in positions if float(p["positionAmt"]) != 0}
    for r in brows:
        sym = r["symbol"]; info = symbol_info.get(sym)
        if not info:
            continue
        actual = held.get(sym)
        if actual:
            cancel_all_orders(sym)
            time.sleep(0.3)
            place_close_market(sym, actual, info)   # 用账户实际数量，避免 reduceOnly 数量过大被拒
            time.sleep(0.2)


def flatten_leftover(symbols: list[str], symbol_info: dict):
    """按账户实际持仓，兜底平掉这些 symbol 的任何残余（防浮点/部分成交留尾）。"""
    try:
        positions = auth_get("/fapi/v2/positionRisk")
    except Exception as e:
        log.warning(f"查持仓失败，跳过残余清扫：{e}")
        return
    held = {p["symbol"]: float(p["positionAmt"]) for p in positions if float(p["positionAmt"]) != 0}
    for sym in set(symbols):
        amt = held.get(sym)
        if not amt:
            continue
        info = symbol_info.get(sym)
        if not info:
            continue
        log.warning(f"  清扫残余持仓 {sym} 数量 {amt}")
        cancel_all_orders(sym)
        time.sleep(0.3)
        place_close_market(sym, amt, info)
        time.sleep(0.2)


def close_batch(brows: list[dict], reason: str, market_now: bool, window_end: datetime | None = None):
    """平掉一个 batch 并回填。market_now=True 立即市价（+10U），否则限价 ladder。"""
    if not LIVE:
        pnl_hint = "（观察模式，不下单）"
        log.info(f"  [dry] 平 batch {reason} 共 {len(brows)} 单 {pnl_hint}")
        return
    _, symbol_info = get_exchange_info()
    if market_now:
        close_batch_market(brows, symbol_info, reason)
    else:
        close_batch_timed(brows, symbol_info, window_end)
    # 兜底：按实际持仓清掉本 batch 各 symbol 的任何残余
    flatten_leftover([r["symbol"] for r in brows], symbol_info)
    _mark_provisional_close(brows, reason)
    log.info(f"  平仓完成，等 {SETTLE_DELAY_SEC}s 回填账单")
    time.sleep(SETTLE_DELAY_SEC)
    writeback_batch(brows, reason)


# ── 回填 ──

def writeback_batch(brows: list[dict], reason: str):
    """对本 batch 每单查 userTrades，回填真实 close_price / pnl / commission / funding。"""
    now_ms = int(time.time() * 1000)
    for r in brows:
        sym = r["symbol"]
        open_dt = datetime.strptime(r["open_time"], "%Y-%m-%d %H:%M:%S")
        open_ms = int(open_dt.timestamp() * 1000)
        try:
            trades = auth_get("/fapi/v1/userTrades", {
                "symbol": sym, "startTime": open_ms - 60_000,
                "endTime": now_ms, "limit": 1000,
            })
        except Exception as e:
            log.warning(f"  {sym}#{r['id']} 查 userTrades 失败：{e}")
            continue
        sell_trades = [t for t in trades if t["side"] == "SELL"]
        buy_trades  = [t for t in trades if t["side"] == "BUY"]
        if not buy_trades:
            log.info(f"  {sym}#{r['id']} 暂无 BUY 成交，跳过（下轮再补）")
            continue

        def weighted_avg(ts):
            qty = sum(float(t["qty"]) for t in ts)
            if qty == 0:
                return 0, 0, 0
            value = sum(float(t["price"]) * float(t["qty"]) for t in ts)
            comm  = sum(float(t["commission"]) for t in ts)
            return value / qty, qty, -abs(comm)

        open_avg, open_qty, open_comm = weighted_avg(sell_trades)
        close_avg, close_qty, close_comm = weighted_avg(buy_trades)
        close_ms = max(int(t["time"]) for t in buy_trades)
        close_time = datetime.fromtimestamp(close_ms / 1000).strftime("%Y-%m-%d %H:%M:%S")

        entry = r["entry_price"] or open_avg or 0
        amt   = abs(r["position_amt"] or close_qty or 0)
        if entry == 0 or amt == 0:
            log.warning(f"  {sym}#{r['id']} entry/amt 为 0，跳过")
            continue
        pnl = (entry - close_avg) * amt           # 做空
        margin = entry * amt / (r["leverage"] or LEVERAGE)
        roe = pnl / margin * 100 if margin else 0
        try:
            funding = query_funding(sym, open_ms, close_ms + 1000)
        except Exception:
            funding = None

        fields = {
            "close_time":       close_time,
            "close_price":      round(close_avg, 8),
            "position_amt":     round(amt, 8),
            "unrealized_pnl":   round(pnl, 4),
            "roe_pct":          round(roe, 2),
            "open_commission":  round(open_comm, 6) if open_comm else None,
            "close_commission": round(close_comm, 6),
            "funding_fee":      round(funding, 6) if funding is not None else None,
            "close_reason":     reason,
        }
        if not r["entry_price"] and open_avg:
            fields["entry_price"] = round(open_avg, 8)
        db.update_open_log_24h(r["id"], fields)
        log.info(f"  {sym}#{r['id']} 回填: close={close_avg:.6f} pnl={pnl:+.4f} "
                 f"roe={roe:+.2f}% funding={funding} [{reason}]")


def monitor_batches():
    """遍历所有未平 batch：+10U 立即市价平；到窗口末定时平。"""
    rows = db.get_open_log_24h_unclosed()
    if not rows:
        return
    batches: dict = {}
    for r in rows:
        batches.setdefault((r["open_anchor"], r["side"]), []).append(r)
    try:
        price_map = get_all_mark_prices()
    except Exception as e:
        log.warning(f"取全量标记价失败：{e}")
        return
    now = datetime.now()
    sl_on = db.get_switch(STOPLOSS_KEY)   # 每轮读一次，看板切换后下一轮（≤30s）即生效
    global _last_sl_on
    if sl_on != _last_sl_on:
        log.info(f"[止损开关] {'开启' if sl_on else '关闭'}（组内合计浮盈触及止损线 → 整组市价平）")
        _last_sl_on = sl_on
    for (anchor, side), brows in batches.items():
        if not anchor:
            continue
        try:
            anchor_dt = datetime.strptime(anchor, "%Y-%m-%d %H:%M:%S")
        except Exception:
            continue
        window_end = anchor_dt + timedelta(hours=WINDOW_HOURS)
        pnl = batch_pnl(brows, price_map)
        tp, sl = risk_lines(batch_size_mult(brows))   # 按该组开仓时的倍数算，不受之后改倍数影响

        if pnl is not None and pnl >= tp:
            log.info(f"★ 组内止盈触发(≥{tp:.0f}U)  {side} @ {anchor}  合计浮盈 {pnl:+.2f}U → 整组市价平")
            close_batch(brows, reason="组内+10u", market_now=True)
            continue
        if sl_on and pnl is not None and pnl <= -sl:
            log.info(f"⛔ 组内止损触发(≤-{sl:.0f}U)  {side} @ {anchor}  合计浮盈 {pnl:+.2f}U → 整组市价平")
            close_batch(brows, reason="止损", market_now=True)
            continue
        if now >= window_end - timedelta(minutes=CLOSE_PREP_MIN):
            log.info(f"batch {side} @ {anchor} 到窗口末（浮盈 {pnl}）→ 定时平")
            close_batch(brows, reason="24h_timed", market_now=False, window_end=window_end)


# ── 一键平仓（看板触发）──

def check_force_close():
    """取走看板的一键平仓请求：把当前所有未平 batch 用市价整组平掉，reason=一键平仓。
    复用 close_batch（市价平 → 残余清扫 → 临时标记 → 回填），与止盈/定时平同一套收尾。"""
    if not LIVE:
        return
    if not db.pop_force_close(SWITCH_KEY):
        return
    rows = db.get_open_log_24h_unclosed()
    if not rows:
        log.info("[一键平仓] 收到指令，但当前无未平持仓，忽略")
        return
    batches: dict = {}
    for r in rows:
        batches.setdefault((r["open_anchor"], r["side"]), []).append(r)
    log.info(f"[一键平仓] 收到看板指令 → 市价平 {len(rows)} 单（{len(batches)} 组）")
    for (anchor, side), brows in batches.items():
        try:
            close_batch(brows, reason="一键平仓", market_now=True)
        except Exception as e:
            log.error(f"[一键平仓] 平 {side} @ {anchor} 异常：{e}", exc_info=True)


# ── 结算前平（开关 PRESETTLE_KEY）──

def _next_settlement(now: datetime) -> datetime:
    """下一个资金费结算点（北京时间 0 / 8 / 16 点整）。"""
    h = ((now.hour // 8) + 1) * 8
    base = now.replace(minute=0, second=0, microsecond=0)
    return base.replace(hour=h % 24) + timedelta(days=1 if h >= 24 else 0)


def check_presettle(now: datetime):
    """结算点前 PRESETTLE_LEAD_MIN 分钟内：对本次预测费率 ≤ PRESETTLE_RATE 的持仓腿，不论盈亏单独市价平，躲掉这笔资金费。
    回测（CHANGELOG 2026-10-28）：只看费率、不看盈亏才成立——费率深负的币里，在赚的腿还在往下砸、在亏的腿正被逼空，
    两者相抵放弃价差≈0，躲掉的资金费是净赚；若只平没亏的腿反而亏。每腿每个结算点只尝试一次；平仓/清扫/回填复用 close_batch。"""
    global _last_ps_on, _presettle_done
    on = db.get_switch(PRESETTLE_KEY)
    if on != _last_ps_on:
        log.info(f"[结算前平开关] {'开启' if on else '关闭'}（结算前 {PRESETTLE_LEAD_MIN} 分钟，预测费率 ≤ {PRESETTLE_RATE:.2f}%/8h 的腿单独市价平）")
        _last_ps_on = on
    if not on or not LIVE:
        return
    s = _next_settlement(now)
    lead = s - now
    if not (timedelta(minutes=1) <= lead <= timedelta(minutes=PRESETTLE_LEAD_MIN)):
        return
    slot = s.strftime("%Y-%m-%d %H:%M")
    _presettle_done = {x for x in _presettle_done if x[0] == slot}   # 只保留当前结算点的记录
    rows = [r for r in db.get_open_log_24h_unclosed() if (slot, r["id"]) not in _presettle_done]
    if not rows:
        return
    try:
        rates = get_all_funding_rates()   # {symbol: lastFundingRate(小数)} = 本次结算的预测费率
    except Exception as e:
        log.warning(f"[结算前平] 取预测费率失败，下一轮重试：{e}")
        return
    to_close = []
    for r in rows:
        _presettle_done.add((slot, r["id"]))
        fr = rates.get(r["symbol"])
        if fr is None:
            continue
        pct = fr * 100
        if pct <= PRESETTLE_RATE:
            log.info(f"[结算前平] {r['symbol']}#{r['id']} 预测费率 {pct:+.3f}%/8h ≤ {PRESETTLE_RATE:.2f}% → 市价平（结算 {slot}）")
            to_close.append(r)
    if to_close:
        close_batch(to_close, reason="结算前平", market_now=True)


# ── 主循环 ──

def _is_in_open_window(now: datetime) -> bool:
    return (now.hour in OPEN_HOURS
            and OPEN_MINUTE <= now.minute < OPEN_MINUTE + OPEN_WINDOW_MIN)


def _open_anchor_of(now: datetime) -> datetime:
    return now.replace(minute=OPEN_MINUTE, second=0, microsecond=0)


def main():
    db.init_db()
    log.info("24h 实盘策略启动  LIVE=%s" % LIVE)
    if not LIVE:
        log.warning("★ 观察模式（未设 REAL_24H_LIVE=1）：只选币/打印/计算，不下真单、不写库")
    log.info(f"  开仓：每天 {OPEN_HOURS} 点 {OPEN_MINUTE} 分")
    log.info(f"  方向：{[d[0] for d in DIRECTIONS]}，各 TOP{TOP_N}")
    log.info(f"  收尾：窗口末=开仓+{WINDOW_HOURS}h（次日 00:00 结算前），前 {CLOSE_PREP_MIN} 分钟起限价 ladder，前 {CLOSE_MARKET_MIN} 分钟市价兜底")
    log.info(f"  结算前平：开关={'开' if db.get_switch(PRESETTLE_KEY) else '关'}  结算前 {PRESETTLE_LEAD_MIN} 分钟，预测费率 ≤ {PRESETTLE_RATE:.2f}%/8h 的腿单独市价平（close_reason=结算前平）")
    log.info(f"  止损：开关={'开' if db.get_switch(STOPLOSS_KEY) else '关'}（看板可切，close_reason=止损）")
    log.info(f"  BTC 过滤：开关={'开' if db.get_switch(BTCFILTER_KEY) else '关'}  开仓时 BTC 24h 涨跌 ≤ {BTC_FILTER_PCT:.2f}% → 本周期不开新仓")
    held = db.get_open_log_24h_unclosed()
    if held:
        tp, sl = risk_lines(batch_size_mult(held))
        log.info(f"  当前持仓：{len(held)} 单  倍数 {batch_size_mult(held)}x  止盈 +{tp:.0f}U / 止损 -{sl:.0f}U")
    try:   # 只是打日志：倍数读取失败不能让进程起不来，否则已有持仓没人管（开仓时会再读，读不到就不开）
        mult = get_size_mult()
        tp, sl = risk_lines(mult)
        log.info(f"  下一组：{LEVERAGE}x 杠杆  倍数 {mult}x（看板可调）  {MARGIN_PER_POS*mult}U/单  名义 {MARGIN_PER_POS*LEVERAGE*mult}U  止盈 +{tp:.0f}U / 止损 -{sl:.0f}U")
    except Exception as e:
        log.error(f"  下一组倍数读取失败，修正前不会开新仓：{e}")

    last_open_anchor = None   # 观察模式下用于同一 anchor 去重
    while True:
        try:
            now = datetime.now()
            # 0) 一键平仓（看板触发，最优先处理）
            try:
                check_force_close()
            except Exception as e:
                log.error(f"一键平仓检查异常：{e}", exc_info=True)
            # 0b) 结算前平（开关；结算点前 5 分钟内）
            try:
                check_presettle(now)
            except Exception as e:
                log.error(f"结算前平检查异常：{e}", exc_info=True)
            # 1) 开仓窗口 XX:30 ~ XX:34
            if _is_in_open_window(now):
                anchor = _open_anchor_of(now)
                anchor_ts = anchor.strftime("%Y-%m-%d %H:%M:%S")
                if LIVE:
                    do_open = any(not _opened_already(anchor_ts, d[0]) for d in DIRECTIONS)
                else:
                    do_open = (anchor_ts != last_open_anchor)
                if do_open:
                    if not db.get_switch(SWITCH_KEY):
                        if last_open_anchor != anchor_ts:
                            log.info(f"[自动开单已关闭] {anchor_ts} 本周期跳过开仓（持仓监控/平仓照常）")
                            last_open_anchor = anchor_ts
                    elif not btc_filter_blocks(anchor_ts):
                        last_open_anchor = anchor_ts
                        try:
                            run_open_cycle(anchor)
                        except Exception as e:
                            log.error(f"开仓周期异常：{e}", exc_info=True)

            # 2) 监控所有 batch（+10U / 窗口末）
            try:
                monitor_batches()
            except Exception as e:
                log.error(f"监控异常：{e}", exc_info=True)

            # 3) 回填重试：已平但真实数值没填上的（userTrades 结算延迟）
            if LIVE:
                try:
                    pending = db.get_open_log_24h_pending_writeback()
                    if pending:
                        by_reason: dict = {}
                        for r in pending:
                            by_reason.setdefault(r.get("close_reason") or "24h_timed", []).append(r)
                        for reason, rows_r in by_reason.items():
                            writeback_batch(rows_r, reason)
                except Exception as e:
                    log.error(f"回填重试异常：{e}", exc_info=True)

            time.sleep(CHECK_INTERVAL)
        except KeyboardInterrupt:
            log.info("退出")
            break
        except Exception as e:
            log.error(f"主循环异常：{e}", exc_info=True)
            time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
