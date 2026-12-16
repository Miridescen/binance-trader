"""24h 实盘的仓位倍数与止盈/止损线 —— 唯一事实源。

交易进程（real_trade_24h.py）按它下单和平仓，看板接口（api.py）按它展示和校验，两边都不另写一份。

倍数 = 相对基准（10U 保证金 / 30U 名义 每单）的放大倍数，看板可调：
  - 开仓周期开始时读一次，整组用同一个值，并写进 open_log_24h.size_mult；
  - 止盈/止损线按“这一组开仓时的倍数”算，中途改倍数只影响下一组，不会动已有持仓的线。
"""
import db
from real_trade_4h import MARGIN_PER_POS, LEVERAGE, TOP_N   # 基准单的保证金/杠杆/单数，与下单用的是同一份

SIZE_MULT_KEY     = "size_mult_24h"
SIZE_MULT_DEFAULT = 15      # 看板没设置过时用这个
SIZE_MULT_MIN     = 1
SIZE_MULT_MAX     = 20      # 硬上限：接口和交易进程都校验，超出则拒绝，防误填
LEGACY_SIZE_MULT  = 15      # 加 size_mult 列之前开的组没有记录倍数，按当时的 15 倍算

TP_PER_UNIT = 13.0   # 归一止盈线：每 1 倍仓位（10 单 × 30U 名义）对应的组内合计浮盈（2026-09-09 由 +10 调至 +13，见 CHANGELOG）
SL_PER_UNIT = 26.0   # 归一止损线：每 1 倍仓位对应的组内合计浮亏（2026-11-12 由 30 收紧到 26，≈ 名义 8.7%，见 CHANGELOG）


def check_size_mult(value) -> int:
    """合法则原样返回，否则抛 ValueError。只收整数（bool 不算）。"""
    if isinstance(value, bool) or not isinstance(value, int) or not SIZE_MULT_MIN <= value <= SIZE_MULT_MAX:
        raise ValueError(f"倍数需为 {SIZE_MULT_MIN}~{SIZE_MULT_MAX} 的整数，收到 {value!r}")
    return value


def get_size_mult() -> int:
    """下一组要用的倍数。库里的值不合法时抛错（调用方不开仓），不悄悄换成别的仓位。"""
    raw = db.get_param(SIZE_MULT_KEY)
    return SIZE_MULT_DEFAULT if raw is None else check_size_mult(raw)


def set_size_mult(value) -> int:
    db.set_param(SIZE_MULT_KEY, check_size_mult(value))
    return value


def batch_size_mult(rows: list[dict]) -> int:
    """一组持仓开仓时用的倍数。"""
    return next((r["size_mult"] for r in rows if r.get("size_mult")), LEGACY_SIZE_MULT)


def risk_lines(mult: int) -> tuple[float, float]:
    """(止盈线, 止损线)，单位 U，均为正数。"""
    return TP_PER_UNIT * mult, SL_PER_UNIT * mult
