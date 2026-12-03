"""Pure deterministic Fimathe strategy core (zero I/O, non-repaint)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from statistics import median
from typing import Sequence
from zoneinfo import ZoneInfo

BRT_TZ = ZoneInfo("America/Sao_Paulo")


class ChannelMode(str, Enum):
    ROLLING_HL = "ROLLING_HL"
    MEDIANA = "MEDIANA"
    MANUAL = "MANUAL"


class CycleState(str, Enum):
    IDLE = "IDLE"
    ARMADO = "ARMADO"
    EM_POSICAO = "EM_POSICAO"


class Direction(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class SmEvent(str, Enum):
    NONE = "NONE"
    ARMADO_COMPRA = "ARMADO_COMPRA"
    ARMADO_VENDA = "ARMADO_VENDA"
    INVALIDADO = "INVALIDADO"
    DISPARO_COMPRA = "DISPARO_COMPRA"
    DISPARO_VENDA = "DISPARO_VENDA"


@dataclass(frozen=True, slots=True)
class OhlcBar:
    """Single closed OHLC bar in chronological order (oldest at index 0)."""

    time_msc: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 1.0


@dataclass(frozen=True, slots=True)
class Channel:
    """Fimathe reference channel with Neutral Zone (ZN) bounds."""

    high: float
    low: float
    midline: float
    zn_low: float
    zn_high: float
    altura: float
    fatiado: bool = False


@dataclass(slots=True)
class FimatheConfig:
    """Configuration parameters for deterministic Fimathe execution."""

    channel_mode: ChannelMode = ChannelMode.ROLLING_HL
    lookback_n: int = 50
    mediana_block_size: int = 10
    manual_high: float = 0.0
    manual_low: float = 0.0
    zn_low_pct: float = 0.35
    zn_high_pct: float = 0.65
    tol_pct: float = 0.05
    use_kid: bool = True
    kid_atr_mult: float = 8.0
    atr_period: int = 14
    tp_mult: float = 2.0
    extra_stop_pts: float = 0.0
    use_break_even: bool = True
    be_trigger_ratio: float = 0.5
    risk_mode: str = "FIXED_LOT"
    risk_pct: float = 2.0
    hora_ini: int = 8
    min_ini: int = 0
    hora_fim: int = 20
    min_fim: int = 0
    spread_max_pts: float = 0.0
    max_gap_atr_mult: float = 0.0
    timeframe_sec: int = 900


def _build_channel(
    high: float,
    low: float,
    zn_low_pct: float = 0.35,
    zn_high_pct: float = 0.65,
    fatiado: bool = False,
) -> Channel:
    hi = max(float(high), float(low))
    lo = min(float(high), float(low))
    altura = max(0.0, hi - lo)
    mid = lo + 0.5 * altura
    zn_lo = lo + float(zn_low_pct) * altura
    zn_hi = lo + float(zn_high_pct) * altura
    return Channel(
        high=hi,
        low=lo,
        midline=mid,
        zn_low=zn_lo,
        zn_high=zn_hi,
        altura=altura,
        fatiado=fatiado,
    )


def calc_atr(bars: Sequence[OhlcBar], period: int = 14) -> float:
    """Compute simple Average True Range over the most recent `period` bars."""
    if not bars:
        return 0.0
    p = max(1, int(period))
    trs: list[float] = []
    for idx, bar in enumerate(bars):
        if idx == 0:
            tr = max(0.0, bar.high - bar.low)
        else:
            prev_c = bars[idx - 1].close
            tr = max(bar.high - bar.low, abs(bar.high - prev_c), abs(bar.low - prev_c))
        trs.append(tr)
    window = trs[-p:]
    return sum(window) / len(window) if window else 0.0


def calc_rolling_hl(
    bars: Sequence[OhlcBar],
    n: int = 50,
    zn_low_pct: float = 0.35,
    zn_high_pct: float = 0.65,
) -> Channel:
    """Compute reference channel from max high / min low of last N closed bars."""
    if not bars:
        return _build_channel(0.0, 0.0, zn_low_pct, zn_high_pct)
    window = bars[-max(1, int(n)) :]
    hi = max(b.high for b in window)
    lo = min(b.low for b in window)
    return _build_channel(hi, lo, zn_low_pct, zn_high_pct)


def calc_mediana(
    bars: Sequence[OhlcBar],
    n: int = 50,
    block_size: int = 10,
    zn_low_pct: float = 0.35,
    zn_high_pct: float = 0.65,
) -> Channel:
    """Compute channel using median block amplitude anchored on the latest block midpoint."""
    if not bars:
        return _build_channel(0.0, 0.0, zn_low_pct, zn_high_pct)
    window = list(bars[-max(1, int(n)) :])
    bs = max(1, int(block_size))
    blocks = [window[i : i + bs] for i in range(0, len(window), bs)]
    amplitudes = [max(b.high for b in blk) - min(b.low for b in blk) for blk in blocks if blk]
    if not amplitudes:
        return _build_channel(0.0, 0.0, zn_low_pct, zn_high_pct)
    med_amp = float(median(amplitudes))
    latest_blk = blocks[-1]
    anchor_mid = 0.5 * (max(b.high for b in latest_blk) + min(b.low for b in latest_blk))
    half = 0.5 * med_amp
    return _build_channel(anchor_mid + half, anchor_mid - half, zn_low_pct, zn_high_pct)


def calc_manual(
    high: float,
    low: float,
    zn_low_pct: float = 0.35,
    zn_high_pct: float = 0.65,
) -> Channel:
    """Build channel from explicit high/low bounds."""
    return _build_channel(high, low, zn_low_pct, zn_high_pct)


def aplicar_kid(
    channel: Channel,
    last_close: float,
    atr: float,
    mult: float = 8.0,
    zn_low_pct: float = 0.35,
    zn_high_pct: float = 0.65,
) -> Channel:
    """Slice oversized channels in half when height exceeds `mult * atr`."""
    if channel.altura <= 0.0 or atr <= 0.0 or mult <= 0.0:
        return channel
    if channel.altura <= mult * atr:
        return channel
    if last_close >= channel.midline:
        return _build_channel(channel.high, channel.midline, zn_low_pct, zn_high_pct, fatiado=True)
    return _build_channel(channel.midline, channel.low, zn_low_pct, zn_high_pct, fatiado=True)


def agora_brt() -> datetime:
    """Return current datetime in America/Sao_Paulo timezone."""
    return datetime.now(BRT_TZ)


def dentro_da_janela(
    now_brt: datetime,
    hora_ini: int,
    min_ini: int,
    hora_fim: int,
    min_fim: int,
) -> bool:
    """Check whether `now_brt` falls inside [start, end), supporting midnight wrap."""
    cur_m = now_brt.hour * 60 + now_brt.minute
    ini_m = int(hora_ini) * 60 + int(min_ini)
    fim_m = int(hora_fim) * 60 + int(min_fim)
    if ini_m == fim_m:
        return True
    if ini_m < fim_m:
        return ini_m <= cur_m < fim_m
    return cur_m >= ini_m or cur_m < fim_m


def gap_violento(curr_open: float, prev_close: float, atr: float, max_mult: float) -> bool:
    """Return True when opening gap exceeds `max_mult * atr`."""
    if max_mult <= 0.0 or atr <= 0.0:
        return False
    return abs(curr_open - prev_close) > (max_mult * atr)


def spread_ok(spread_pts: float, spread_max_pts: float) -> bool:
    """Return True when spread is within allowed maximum (<= 0 disables filter)."""
    if spread_max_pts <= 0.0:
        return True
    return spread_pts <= spread_max_pts


def nivel_break_even(entry: float, tp: float, direction: Direction, ratio: float = 0.5) -> float:
    """Compute trigger price for 0x0 break-even."""
    dist = abs(tp - entry) * float(ratio)
    return (entry + dist) if direction == Direction.BUY else (entry - dist)


def atingiu_break_even(
    price: float,
    entry: float,
    tp: float,
    direction: Direction,
    ratio: float = 0.5,
) -> bool:
    """Return True once market price reaches the 0x0 trigger level."""
    trigger = nivel_break_even(entry, tp, direction, ratio)
    if direction == Direction.BUY:
        return price >= trigger
    return price <= trigger


def calc_lote_risco(
    equity: float,
    risk_pct: float,
    sl_dist_price: float,
    lot_value_per_price_unit: float,
    min_lot: float = 0.01,
    max_lot: float = 100.0,
    step_lot: float = 0.01,
) -> float:
    """Compute position volume from equity risk percentage, clamped to broker lot steps."""
    if equity <= 0.0 or risk_pct <= 0.0 or sl_dist_price <= 0.0 or lot_value_per_price_unit <= 0.0:
        return min_lot
    risk_money = equity * (risk_pct / 100.0)
    raw_lot = risk_money / (sl_dist_price * lot_value_per_price_unit)
    step = max(1e-6, float(step_lot))
    snapped = round(round(raw_lot / step) * step, 6)
    return max(float(min_lot), min(float(max_lot), snapped))


class CycleStateMachine:
    """One-shot non-repaint Fimathe cycle state machine."""

    def __init__(self) -> None:
        self.state: CycleState = CycleState.IDLE
        self.armed_direction: Direction | None = None
        self.last_bar_ts_msc: int = 0
        self.break_even_applied: bool = False

    def on_position_closed(self) -> None:
        """Reset cycle state after the active position is closed."""
        self.state = CycleState.IDLE
        self.armed_direction = None
        self.break_even_applied = False

    def sync_open_position(self, direction: Direction | None = None) -> None:
        """Synchronize state when an open position already exists (e.g. after restart)."""
        self.state = CycleState.EM_POSICAO
        if direction is not None:
            self.armed_direction = direction

    def update(self, bar_open: float, channel: Channel, tol_pct: float = 0.05) -> SmEvent:
        """Evaluate state transition on a newly closed bar opening price."""
        if channel.altura <= 0.0:
            return SmEvent.NONE

        tol = max(0.0, float(tol_pct)) * channel.altura

        if self.state == CycleState.EM_POSICAO:
            return SmEvent.NONE

        if self.state == CycleState.IDLE:
            if bar_open <= channel.low + tol:
                self.state = CycleState.ARMADO
                self.armed_direction = Direction.BUY
                return SmEvent.ARMADO_COMPRA
            if bar_open >= channel.high - tol:
                self.state = CycleState.ARMADO
                self.armed_direction = Direction.SELL
                return SmEvent.ARMADO_VENDA
            return SmEvent.NONE

        # self.state == CycleState.ARMADO
        if self.armed_direction == Direction.BUY:
            if bar_open < channel.low - tol:
                self.state = CycleState.IDLE
                self.armed_direction = None
                return SmEvent.INVALIDADO
            if bar_open >= channel.zn_high:
                self.state = CycleState.EM_POSICAO
                self.break_even_applied = False
                return SmEvent.DISPARO_COMPRA
            return SmEvent.NONE

        if self.armed_direction == Direction.SELL:
            if bar_open > channel.high + tol:
                self.state = CycleState.IDLE
                self.armed_direction = None
                return SmEvent.INVALIDADO
            if bar_open <= channel.zn_low:
                self.state = CycleState.EM_POSICAO
                self.break_even_applied = False
                return SmEvent.DISPARO_VENDA
            return SmEvent.NONE

        return SmEvent.NONE
