from __future__ import annotations

from pathlib import Path

import pytest

from prado_linux.config import MATH_BOT_TEMPLATES, PradoServerConfig
from prado_linux.engine import PradoTradingService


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
