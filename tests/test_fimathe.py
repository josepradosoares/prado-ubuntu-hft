from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from prado_linux.fimathe import (
    Channel,
    ChannelMode,
    CycleState,
    CycleStateMachine,
    Direction,
    FimatheConfig,
    OhlcBar,
    SmEvent,
    aplicar_kid,
    atingiu_break_even,
    calc_atr,
    calc_lote_risco,
    calc_manual,
    calc_mediana,
    calc_rolling_hl,
    dentro_da_janela,
    gap_violento,
    nivel_break_even,
    spread_ok,
)


def _make_bars(
    ranges: list[tuple[float, float, float, float]],
    start_ms: int = 1_700_000_000_000,
    step_ms: int = 900_000,
) -> list[OhlcBar]:
    return [
        OhlcBar(
            time_msc=start_ms + i * step_ms,
            open=o,
            high=h,
            low=l,
            close=c,
            volume=100.0,
        )
        for i, (o, h, l, c) in enumerate(ranges)
    ]


def test_calc_rolling_hl_and_zn_levels() -> None:
    bars = _make_bars([(102, 105, 100, 103), (103, 110, 101, 108), (108, 109, 104, 106)])
    ch = calc_rolling_hl(bars, n=3)
    assert ch.low == pytest.approx(100.0)
    assert ch.high == pytest.approx(110.0)
    assert ch.altura == pytest.approx(10.0)
    assert ch.midline == pytest.approx(105.0)
    assert ch.zn_low == pytest.approx(103.5)
    assert ch.zn_high == pytest.approx(106.5)
    assert ch.fatiado is False


def test_calc_mediana_ignores_outlier_wick() -> None:
    # 5 blocks of 4 bars: 4 blocks have amplitude 2.0, 1 block has an outlier wick of 50.0
    raw: list[tuple[float, float, float, float]] = []
    for b in range(5):
        for j in range(4):
            if b == 1 and j == 2:
                raw.append((101.0, 150.0, 100.0, 101.0))
            else:
                raw.append((100.5, 102.0, 100.0, 101.0))
    bars = _make_bars(raw)
    ch = calc_mediana(bars, n=20, block_size=4)
    assert ch.altura == pytest.approx(2.0)
    assert ch.midline == pytest.approx(101.0)
    assert ch.low == pytest.approx(100.0)
    assert ch.high == pytest.approx(102.0)


def test_calc_manual_swaps_if_inverted() -> None:
    ch = calc_manual(high=100.0, low=110.0)
    assert ch.low == pytest.approx(100.0)
    assert ch.high == pytest.approx(110.0)
    assert ch.altura == pytest.approx(10.0)


def test_aplicar_kid_slices_active_half() -> None:
    ch = calc_manual(high=120.0, low=100.0)
    sliced_top = aplicar_kid(ch, last_close=112.0, atr=2.0, mult=8.0)
    assert sliced_top.fatiado is True
    assert sliced_top.low == pytest.approx(110.0)
    assert sliced_top.high == pytest.approx(120.0)
    assert sliced_top.altura == pytest.approx(10.0)

    sliced_bot = aplicar_kid(ch, last_close=105.0, atr=2.0, mult=8.0)
    assert sliced_bot.fatiado is True
    assert sliced_bot.low == pytest.approx(100.0)
    assert sliced_bot.high == pytest.approx(110.0)


def test_degenerate_zero_height_channel_safe() -> None:
    ch = calc_manual(high=105.0, low=105.0)
    assert ch.altura == 0.0
    after_kid = aplicar_kid(ch, last_close=105.0, atr=0.0, mult=8.0)
    assert after_kid.altura == 0.0
    sm = CycleStateMachine()
    assert sm.update(105.0, after_kid) == SmEvent.NONE
    assert sm.state == CycleState.IDLE
    assert calc_lote_risco(10000.0, 2.0, 0.0, 100000.0, min_lot=0.01) == pytest.approx(0.01)


def test_state_machine_one_shot_buy_and_invalidation() -> None:
    ch = calc_manual(high=110.0, low=100.0)  # tol 5% = 0.5, zn_low=103.5, zn_high=106.5
    sm = CycleStateMachine()

    # Inside ZN -> stays IDLE
    assert sm.update(105.0, ch, tol_pct=0.05) == SmEvent.NONE
    assert sm.state == CycleState.IDLE

    # Touches low + tol (100.5) -> ARMADO BUY
    assert sm.update(100.4, ch, tol_pct=0.05) == SmEvent.ARMADO_COMPRA
    assert sm.state == CycleState.ARMADO
    assert sm.armed_direction == Direction.BUY

    # Breaks zn_high (106.5) -> DISPARO_COMPRA & EM_POSICAO
    assert sm.update(106.6, ch, tol_pct=0.05) == SmEvent.DISPARO_COMPRA
    assert sm.state == CycleState.EM_POSICAO

    # One-shot: subsequent updates while EM_POSICAO return NONE
    assert sm.update(100.2, ch, tol_pct=0.05) == SmEvent.NONE

    # Closing position resets to IDLE
    sm.on_position_closed()
    assert sm.state == CycleState.IDLE
    assert sm.armed_direction is None

    # Invalidation test: armed BUY, then price drops below low - tol (99.5)
    assert sm.update(100.2, ch, tol_pct=0.05) == SmEvent.ARMADO_COMPRA
    assert sm.update(99.4, ch, tol_pct=0.05) == SmEvent.INVALIDADO
    assert sm.state == CycleState.IDLE


def test_state_machine_sell_and_invalidation() -> None:
    ch = calc_manual(high=110.0, low=100.0)
    sm = CycleStateMachine()
    assert sm.update(109.6, ch, tol_pct=0.05) == SmEvent.ARMADO_VENDA
    assert sm.armed_direction == Direction.SELL
    assert sm.update(103.4, ch, tol_pct=0.05) == SmEvent.DISPARO_VENDA
    assert sm.state == CycleState.EM_POSICAO

    sm.on_position_closed()
    assert sm.update(109.6, ch, tol_pct=0.05) == SmEvent.ARMADO_VENDA
    assert sm.update(110.6, ch, tol_pct=0.05) == SmEvent.INVALIDADO
    assert sm.state == CycleState.IDLE


def test_dentro_da_janela_midnight_wrap() -> None:
    tz = ZoneInfo("America/Sao_Paulo")
    assert dentro_da_janela(datetime(2026, 12, 3, 23, 30, tzinfo=tz), 22, 0, 6, 0) is True
    assert dentro_da_janela(datetime(2026, 12, 4, 2, 0, tzinfo=tz), 22, 0, 6, 0) is True
    assert dentro_da_janela(datetime(2026, 12, 4, 12, 0, tzinfo=tz), 22, 0, 6, 0) is False
    assert dentro_da_janela(datetime(2026, 12, 3, 9, 0, tzinfo=tz), 8, 0, 20, 0) is True
    assert dentro_da_janela(datetime(2026, 12, 3, 21, 0, tzinfo=tz), 8, 0, 20, 0) is False


def test_break_even_atr_filters_and_risk_lot() -> None:
    assert nivel_break_even(100.0, 120.0, Direction.BUY, ratio=0.5) == pytest.approx(110.0)
    assert atingiu_break_even(110.0, 100.0, 120.0, Direction.BUY, ratio=0.5) is True
    assert atingiu_break_even(109.9, 100.0, 120.0, Direction.BUY, ratio=0.5) is False
    assert atingiu_break_even(90.0, 100.0, 80.0, Direction.SELL, ratio=0.5) is True

    bars = _make_bars([(100, 102, 99, 101)] * 20)
    assert calc_atr(bars, period=14) == pytest.approx(3.0)

    assert gap_violento(110.0, 100.0, atr=2.0, max_mult=3.0) is True
    assert gap_violento(103.0, 100.0, atr=2.0, max_mult=3.0) is False
    assert spread_ok(25.0, 30.0) is True
    assert spread_ok(35.0, 30.0) is False
    assert spread_ok(100.0, 0.0) is True

    # equity=10000, risk=2% ($200), sl_dist=0.0020, lot_value=100000 ($200/lot) -> 1.00 lot
    lot = calc_lote_risco(10000.0, 2.0, 0.0020, 100000.0, min_lot=0.01, max_lot=10.0, step_lot=0.01)
    assert lot == pytest.approx(1.0)
    cfg = FimatheConfig()
    assert cfg.channel_mode == ChannelMode.ROLLING_HL
