from __future__ import annotations

import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from prado_linux.config import PradoServerConfig
from prado_linux.ctrader_client import (
    PT_AMEND_POSITION_SLTP_REQ,
    PT_GET_TRENDBARS_REQ,
    CTraderClient,
)
from prado_linux.engine import CTraderUniversalConnector, TickRecord
from prado_linux.fimathe import OhlcBar


def _make_stub_client() -> CTraderClient:
    client = CTraderClient.__new__(CTraderClient)
    client._require_ctid = MagicMock(return_value=12345)  # type: ignore[method-assign]
    client._resolve_symbol_id = MagicMock(return_value=1)  # type: ignore[method-assign]
    client.get_symbol_details = MagicMock(return_value={"digits": 5})  # type: ignore[method-assign]
    client._stream_lock = __import__("threading").Lock()
    client._stream_positions = {}
    return client


def test_get_ohlc_bars_decodes_trendbar_deltas() -> None:
    client = _make_stub_client()
    # Price scale = 100_000 -> 1.10000 = 110000
    client._send_rpc = MagicMock(  # type: ignore[method-assign]
        return_value={
            "payload": {
                "trendbar": [
                    {
                        "utcTimestampInMinutes": 28_000_015,
                        "low": 110_000,
                        "deltaOpen": 50,
                        "deltaHigh": 120,
                        "deltaClose": 90,
                        "volume": 25,
                    },
                    {
                        "utcTimestampInMinutes": 28_000_000,
                        "low": 109_800,
                        "deltaOpen": 10,
                        "deltaHigh": 100,
                        "deltaClose": 80,
                        "volume": 10,
                    },
                ]
            }
        }
    )

    bars = client.get_ohlc_bars("EURUSD", count=50, granularity=900)
    assert len(bars) == 2
    assert isinstance(bars[0], OhlcBar)
    # Chronological order: older bar first
    assert bars[0].time_msc == 28_000_000 * 60_000
    assert bars[0].low == pytest.approx(1.09800)
    assert bars[0].open == pytest.approx(1.09810)
    assert bars[0].high == pytest.approx(1.09900)
    assert bars[0].close == pytest.approx(1.09880)

    assert bars[1].time_msc == 28_000_015 * 60_000
    assert bars[1].high == pytest.approx(1.10120)
    client._send_rpc.assert_called_once()
    assert client._send_rpc.call_args[0][0] == PT_GET_TRENDBARS_REQ


def test_amend_position_sltp_sends_2110() -> None:
    client = _make_stub_client()
    client._send_rpc = MagicMock(return_value={"payload": {"executionType": 3}})  # type: ignore[method-assign]

    ok, msg = client.amend_position_sltp("987654", stop_loss=1.08500, take_profit=1.09500)
    assert ok is True
    assert "987654" in msg
    client._send_rpc.assert_called_once_with(
        PT_AMEND_POSITION_SLTP_REQ,
        {
            "ctidTraderAccountId": 12345,
            "positionId": 987654,
            "stopLoss": 1.085,
            "takeProfit": 1.095,
        },
    )


def test_engine_get_ohlc_bars_caches_until_next_bar() -> None:
    cfg = PradoServerConfig(connection_mode="CTRADER_CLOUD")
    conn = CTraderUniversalConnector(cfg)
    mock_client = MagicMock()
    now_ms = int(time.time() * 1000)
    bar_bucket_ms = (now_ms // 900_000) * 900_000
    mock_client.get_ohlc_bars.return_value = [
        OhlcBar(time_msc=bar_bucket_ms - 900_000, open=1.1, high=1.11, low=1.09, close=1.105),
        OhlcBar(time_msc=bar_bucket_ms, open=1.105, high=1.112, low=1.101, close=1.108),
    ]
    conn._client = mock_client

    first = conn.get_ohlc_bars("EURUSD", count=50, granularity=900)
    second = conn.get_ohlc_bars("EURUSD", count=50, granularity=900)
    assert len(first) == 2
    assert len(second) == 2
    assert mock_client.get_ohlc_bars.call_count == 1


def test_engine_simulation_amend_position_sltp_updates_sl() -> None:
    cfg = PradoServerConfig(connection_mode="SIMULATION")
    conn = CTraderUniversalConnector(cfg)
    conn._sim_positions.append(
        {
            "ticket": 42,
            "symbol": "EURUSD",
            "type": "BUY",
            "price_open": 1.1000,
            "sl": 1.0950,
            "tp": 1.1100,
            "profit": 10.0,
        }
    )

    ok, _ = conn.amend_position_sltp(42, stop_loss=1.1000)
    assert ok is True
    assert conn._sim_positions[0]["sl"] == pytest.approx(1.1000)
