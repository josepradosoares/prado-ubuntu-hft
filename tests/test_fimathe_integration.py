from __future__ import annotations

from pathlib import Path

import pytest

from unittest.mock import MagicMock

from prado_linux.config import MATH_BOT_TEMPLATES, PradoServerConfig
from prado_linux.engine import PradoTradingService
from prado_linux.fimathe import CycleState, OhlcBar


def _make_sim_engine(tmp_path: Path) -> PradoTradingService:
    cfg = PradoServerConfig(connection_mode="SIMULATION", auto_trading_enabled=True)
    return PradoTradingService(cfg, tmp_path / "config.json")


def test_fimathe_template_registered_in_math_bot_templates() -> None:
    tpl = next((t for t in MATH_BOT_TEMPLATES if t["template_id"] == "FIMATHE_CHANNEL"), None)
    assert tpl is not None
    assert tpl["operation_mode"] == "FIMATHE"
    assert tpl["fimathe_channel_mode"] == "ROLLING_HL"
    assert tpl["fimathe_lookback_n"] == 50
    assert tpl["fimathe_use_be"] is True


def test_create_bot_persists_fimathe_fields_with_defaults(tmp_path: Path) -> None:
    eng = _make_sim_engine(tmp_path)
    bot = eng.create_bot(
        {
            "symbol": "EURUSD",
            "bot_template_id": "FIMATHE_CHANNEL",
            "fimathe_channel_mode": "MEDIANA",
            "fimathe_lookback_n": 60,
            "fimathe_use_kid": False,
        }
    )
    assert bot["bot_template_id"] == "FIMATHE_CHANNEL"
    assert bot["operation_mode"] == "FIMATHE"
    assert bot["fimathe_channel_mode"] == "MEDIANA"
    assert bot["fimathe_lookback_n"] == 60
    assert bot["fimathe_use_kid"] is False
    assert bot["fimathe_tp_mult"] == pytest.approx(2.0)
    assert bot["fimathe_use_be"] is True
    assert bot["fimathe_timeframe_sec"] == 900


def _make_ohlc_series(opens_highs_lows_closes: list[tuple[float, float, float, float]], step_ms: int = 900_000) -> list[OhlcBar]:
    base = 1_700_000_000_000
    return [
        OhlcBar(time_msc=base + i * step_ms, open=o, high=h, low=l, close=c, volume=10.0)
        for i, (o, h, l, c) in enumerate(opens_highs_lows_closes)
    ]


def test_live_fimathe_syncs_open_position_on_restart(tmp_path: Path) -> None:
    eng = _make_sim_engine(tmp_path)
    bot = eng.create_bot(
        {
            "name": "FimatheTest",
            "symbol": "EURUSD",
            "bot_template_id": "FIMATHE_CHANNEL",
            "fimathe_hora_ini": 0,
            "fimathe_min_ini": 0,
            "fimathe_hora_fim": 0,
            "fimathe_min_fim": 0,
        }
    )
    eng.connector.place_order = MagicMock(return_value=(True, "ok"))  # type: ignore[method-assign]
    positions = [
        {
            "ticket": 101,
            "symbol": "EURUSD",
            "type": "BUY",
            "price_open": 1.1000,
            "sl": 1.0950,
            "tp": 1.1100,
            "comment": "FimatheTest",
            "bot_name": "FimatheTest",
        }
    ]

    eng._evaluate_fimathe_bot(bot, last_price=1.1010, spread_pts=0.00010, positions=positions, risk_locked=False)
    sm = eng._fimathe_states[bot["bot_id"]]
    assert sm.state == CycleState.EM_POSICAO
    eng.connector.place_order.assert_not_called()


def test_live_fimathe_triggers_0x0_break_even_once(tmp_path: Path) -> None:
    eng = _make_sim_engine(tmp_path)
    bot = eng.create_bot(
        {
            "name": "FimatheBE",
            "symbol": "EURUSD",
            "bot_template_id": "FIMATHE_CHANNEL",
            "fimathe_use_be": True,
            "fimathe_be_ratio": 0.5,
        }
    )
    eng.connector.amend_position_sltp = MagicMock(return_value=(True, "ok"))  # type: ignore[method-assign]
    positions = [
        {
            "ticket": 202,
            "symbol": "EURUSD",
            "type": "BUY",
            "price_open": 1.1000,
            "sl": 1.0950,
            "tp": 1.1100,
            "comment": "FimatheBE",
            "bot_name": "FimatheBE",
        }
    ]

    # At 1.1055 (>= 1.1000 + 0.5 * 0.0100 = 1.1050) -> triggers amend once
    eng._evaluate_fimathe_bot(bot, last_price=1.1055, spread_pts=0.00010, positions=positions, risk_locked=False)
    eng._evaluate_fimathe_bot(bot, last_price=1.1060, spread_pts=0.00010, positions=positions, risk_locked=False)
    eng.connector.amend_position_sltp.assert_called_once_with(202, stop_loss=1.1000)


def test_live_fimathe_non_repaint_evaluates_once_per_closed_bar(tmp_path: Path) -> None:
    eng = _make_sim_engine(tmp_path)
    bot = eng.create_bot(
        {
            "name": "FimatheNR",
            "symbol": "EURUSD",
            "bot_template_id": "FIMATHE_CHANNEL",
            "fimathe_channel_mode": "MANUAL",
            "fimathe_manual_high": 1.1100,
            "fimathe_manual_low": 1.1000,
            "fimathe_use_kid": False,
            "fimathe_hora_ini": 0,
            "fimathe_min_ini": 0,
            "fimathe_hora_fim": 0,
            "fimathe_min_fim": 0,
        }
    )
    # Closed bar touches low (1.1002 -> ARMADO BUY)
    bars = _make_ohlc_series([(1.1050, 1.1060, 1.1040, 1.1050), (1.1002, 1.1020, 1.1000, 1.1015)])
    eng.connector.get_ohlc_bars = MagicMock(return_value=bars)  # type: ignore[method-assign]
    eng.connector.place_order = MagicMock(return_value=(True, "ok"))  # type: ignore[method-assign]

    eng._evaluate_fimathe_bot(bot, last_price=1.1015, spread_pts=0.00010, positions=[], risk_locked=False)
    assert eng._fimathe_states[bot["bot_id"]].state == CycleState.ARMADO

    # Same bar timestamp again -> must NOT re-evaluate even if price moved
    eng._evaluate_fimathe_bot(bot, last_price=1.1080, spread_pts=0.00010, positions=[], risk_locked=False)
    eng.connector.place_order.assert_not_called()


def test_live_fimathe_converts_pts_using_symbol_digits(tmp_path: Path) -> None:
    eng = _make_sim_engine(tmp_path)
    bot = eng.create_bot(
        {
            "name": "FimatheSpread",
            "symbol": "EURUSD",
            "bot_template_id": "FIMATHE_CHANNEL",
            "fimathe_channel_mode": "MANUAL",
            "fimathe_manual_high": 1.1100,
            "fimathe_manual_low": 1.1000,
            "fimathe_use_kid": False,
            "fimathe_spread_max_pts": 30.0,  # 30 * 10^-5 = 0.00030
            "fimathe_hora_ini": 0,
            "fimathe_min_ini": 0,
            "fimathe_hora_fim": 0,
            "fimathe_min_fim": 0,
        }
    )
    bars = _make_ohlc_series([(1.1050, 1.1060, 1.1040, 1.1050), (1.1002, 1.1020, 1.1000, 1.1015)])
    eng.connector.get_ohlc_bars = MagicMock(return_value=bars)  # type: ignore[method-assign]
    eng.connector.place_order = MagicMock(return_value=(True, "ok"))  # type: ignore[method-assign]

    # Spread 0.00050 (50 pts > 30 pts) -> blocked
    eng._evaluate_fimathe_bot(bot, last_price=1.1015, spread_pts=0.00050, positions=[], risk_locked=False)
    assert bot["last_signal"] == "BLOCKED_SPREAD"
    assert eng._fimathe_states[bot["bot_id"]].state == CycleState.IDLE


def test_backtest_fimathe_uses_ohlc_and_conservative_0x0(tmp_path: Path) -> None:
    eng = _make_sim_engine(tmp_path)
    # Build deterministic OHLC bars:
    # 1) 10 bars establishing channel [1.1000, 1.1100]
    # 2) bar with open=1.1002 (ARMADO BUY)
    # 3) bar with open=1.1070 (DISPARO_COMPRA at 1.1070, SL=1.1000, TP=1.1070+0.0200=1.1270, 0x0=1.1170)
    # 4) bar hitting high=1.1180 (triggers 0x0 -> SL moves to 1.1070)
    # 5) bar hitting low=1.1060 (hits BE SL at 1.1070 -> 0 PnL instead of -0.0070!)
    series = [(1.1050, 1.1100, 1.1000, 1.1050) for _ in range(10)]
    series.append((1.1002, 1.1040, 1.1000, 1.1030))
    series.append((1.1070, 1.1090, 1.1060, 1.1080))
    series.append((1.1080, 1.1180, 1.1075, 1.1150))
    series.append((1.1150, 1.1160, 1.1060, 1.1065))
    bars = _make_ohlc_series(series)
    eng.connector.get_ohlc_bars = MagicMock(return_value=bars)  # type: ignore[method-assign]

    report = eng._run_single_backtest_locked(
        "EURUSD",
        {
            "bot_template_id": "FIMATHE_CHANNEL",
            "timeframe": "M15",
            "fimathe_channel_mode": "ROLLING_HL",
            "fimathe_lookback_n": 10,
            "fimathe_use_kid": False,
            "fimathe_use_be": True,
            "fimathe_be_ratio": 0.5,
            "fimathe_hora_ini": 0,
            "fimathe_min_ini": 0,
            "fimathe_hora_fim": 0,
            "fimathe_min_fim": 0,
        },
    )
    assert report["operation_mode"] == "FIMATHE"
    assert report["total_trades"] >= 1
    assert report["trades"][0]["reason"] == "BE_0X0"
    assert report["trades"][0]["pnl"] == pytest.approx(0.0)
    assert "expectancy" in report
    assert "max_consecutive_wins" in report
    eng.connector.get_ohlc_bars.assert_called_with("EURUSD", count=800, granularity=900)


def test_backtest_fimathe_respects_period_5y_bar_limit(tmp_path: Path) -> None:
    eng = _make_sim_engine(tmp_path)
    bars = _make_ohlc_series([(1.1050, 1.1100, 1.1000, 1.1050) for _ in range(20)])
    eng.connector.get_ohlc_bars = MagicMock(return_value=bars)  # type: ignore[method-assign]
    eng._run_single_backtest_locked(
        "XAUUSD",
        {"bot_template_id": "FIMATHE_CHANNEL", "timeframe": "M1", "period": "ALL_TIME"},
    )
    eng.connector.get_ohlc_bars.assert_called_with("XAUUSD", count=5000, granularity=60)


def test_backtest_fimathe_tick_by_tick_mode(tmp_path: Path) -> None:
    eng = _make_sim_engine(tmp_path)
    report = eng._run_single_backtest_locked(
        "EURUSD",
        {
            "bot_template_id": "FIMATHE_CHANNEL",
            "timeframe": "TICKS",
            "period": "CUSTOM",
            "tick_count": 1200,
            "fimathe_channel_mode": "ROLLING_HL",
            "fimathe_lookback_n": 20,
        },
    )
    assert report["operation_mode"] == "FIMATHE"
    assert report["timeframe"] == "TICKS"
    assert report["ticks_processed"] >= 400
