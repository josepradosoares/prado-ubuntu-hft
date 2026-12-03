# Fimathe Strategy (`FIMATHE_CHANNEL`) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Integrar a metodologia determinística Fimathe (`FIMATHE_CHANNEL`) nativamente no `prado_linux/` (núcleo puro, cTrader Open API, motor ao vivo, backtest OHLC e UI React).

**Architecture:** Um módulo puro sem I/O (`prado_linux/fimathe.py`) concentra canais (`ROLLING_HL`, `MEDIANA`, `MANUAL`), fatiamento `KID` (`ATR(14)`), máquina de estados *one-shot* (`IDLE → ARMADO → EM_POSICAO`), filtros e `0x0` (Break-Even). O `ctrader_client.py` ganha `get_ohlc_bars` (`2137`) e `amend_position_sltp` (`2110`), o `engine.py` orquestra execução *non-repaint* + `0x0` por tick + backtest OHLC, e o React exibe os campos condicionalmente no mesmo padrão do `GRID_LINEAR_HFT`.

**Tech Stack:** Python 3.11+, `dataclasses`, `enum`, `zoneinfo`, `pytest` + `pytest-cov`, React 18 + TypeScript + Vite + Tailwind CSS.

**Spec:** `docs/superpowers/specs/2026-12-03-fimathe-strategy-design.md`

---

## Global Constraints

- cTrader Open API exclusivo via WebSocket JSON porta `5036` (`.agent/rules/ctrader-api.md`), escala de preço `100_000`, ordens `MARKET` (`orderType = 1`) com `relativeStopLoss` / `relativeTakeProfit`.
- Rate limit histórico (`PT_GET_TRENDBARS_REQ = 2137`): máximo `5 req/s` — cachear velas por `(symbol, granularity)` até o fechamento do próximo candle.
- Nunca fazer fallback silencioso `DEMO → REAL` e nunca reenviar `ProtoOANewOrderReq` após timeout sem reconciliar.
- `spread_max_pts` e `extra_stop_pts` são expressos em pontos da corretora (`10^-digits`) e convertidos via `digits` do símbolo.
- TDD obrigatório e cobertura mínima de **80%** (`PYTHONPATH=. python -m pytest tests --cov=prado_linux --cov-fail-under=80`).
- Frontend compilado e validado com `cd frontend && npm run build`.

## Review Focus

1. **Canal degenerado (`high == low`, altura zero):** não deve dividir por zero em `aplicar_kid` / `calc_lote_risco` nem disparar entradas falsas; retornar `SmEvent.NONE` com canal inválido ignorado (Task 1).
2. **Janela horária cruzando meia-noite (ex.: `22:00`–`06:00` BRT):** `dentro_da_janela` deve aceitar `23:30` e `02:00` e bloquear `12:00` (Task 1).
3. **Restart do bot com posição já aberta na cTrader:** `_evaluate_fimathe_bot` deve sincronizar `CycleStateMachine` para `EM_POSICAO` na primeira iteração sem abrir segunda posição (*one-shot*) (Task 4).
4. **Rate limit `2137` em `get_ohlc_bars`:** chamadas repetidas dentro da mesma vela (a cada tick do loop) devem servir do cache sem disparar nova RPC até a virada da barra (Task 2).
5. **Desempate conservador intrabarra no backtest OHLC:** se uma mesma barra toca `SL` e `0x0` (ou `0x0` e `TP`), `SL` é avaliado antes de `0x0`, e `0x0` antes de `TP` (Task 4).

---

### Task 1: Núcleo Puro Fimathe (`prado_linux/fimathe.py`)

**Files:**
- Create: `prado_linux/fimathe.py`
- Test: `tests/test_fimathe.py`

**Interfaces:**
- Produces:
  - `ChannelMode`, `CycleState`, `Direction`, `SmEvent` (`Enum`)
  - `OhlcBar(time_msc: int, open: float, high: float, low: float, close: float, volume: float = 1.0)`
  - `Channel(high: float, low: float, midline: float, zn_low: float, zn_high: float, altura: float, fatiado: bool = False)`
  - `FimatheConfig(...)`
  - `calc_atr(bars: Sequence[OhlcBar], period: int = 14) -> float`
  - `calc_rolling_hl(bars: Sequence[OhlcBar], n: int = 50, zn_low_pct: float = 0.35, zn_high_pct: float = 0.65) -> Channel`
  - `calc_mediana(bars: Sequence[OhlcBar], n: int = 50, block_size: int = 10, zn_low_pct: float = 0.35, zn_high_pct: float = 0.65) -> Channel`
  - `calc_manual(high: float, low: float, zn_low_pct: float = 0.35, zn_high_pct: float = 0.65) -> Channel`
  - `aplicar_kid(channel: Channel, last_close: float, atr: float, mult: float = 8.0, zn_low_pct: float = 0.35, zn_high_pct: float = 0.65) -> Channel`
  - `dentro_da_janela(now_brt: datetime, hora_ini: int, min_ini: int, hora_fim: int, min_fim: int) -> bool`
  - `gap_violento(curr_open: float, prev_close: float, atr: float, max_mult: float) -> bool`
  - `spread_ok(spread_pts: float, spread_max_pts: float) -> bool`
  - `nivel_break_even(entry: float, tp: float, direction: Direction, ratio: float = 0.5) -> float`
  - `atingiu_break_even(price: float, entry: float, tp: float, direction: Direction, ratio: float = 0.5) -> bool`
  - `calc_lote_risco(equity: float, risk_pct: float, sl_dist_price: float, lot_value_per_price_unit: float, min_lot: float = 0.01, max_lot: float = 100.0, step_lot: float = 0.01) -> float`
  - `CycleStateMachine` (`state`, `armed_direction`, `last_bar_ts_msc`, `break_even_applied`, `update(bar_open, channel, tol_pct=0.05) -> SmEvent`, `on_position_closed() -> None`)

- [ ] **Step 1: Write failing unit tests in `tests/test_fimathe.py`**

Testar:
- `test_calc_rolling_hl_and_zn_levels`: canal `[100, 110]` → `altura=10`, `midline=105`, `zn_low=103.5`, `zn_high=106.5`.
- `test_calc_mediana_ignores_outlier_wick`: 5 blocos de 10 barras onde 1 barra tem pavio extremo; mediana mantém altura estável dos blocos normais.
- `test_aplicar_kid_slices_active_half`: canal `altura=20` com `atr=2.0`, `mult=8.0` (`20 > 16`) e `last_close >= midline` → `[midline, high]`, `fatiado=True`.
- `test_degenerate_zero_height_channel_safe`: `high == low` → `altura == 0.0`, `aplicar_kid` não quebra, `CycleStateMachine.update` retorna `SmEvent.NONE`, `calc_lote_risco` retorna `min_lot`.
- `test_state_machine_one_shot_buy_and_invalidation`: `IDLE` → toque `low + tol` (`ARMADO` BUY) → rompe `zn_high` (`DISPARO_COMPRA`, `EM_POSICAO`) → nova chamada em `EM_POSICAO` retorna `NONE`; teste separado para `INVALIDADO` quando `bar_open < low - tol`.
- `test_dentro_da_janela_midnight_wrap`: `22:00`–`06:00` aceita `23:30` e `02:00`, bloqueia `12:00`.
- `test_break_even_and_risk_lot`: `nivel_break_even(100, 120, BUY, 0.5) == 110`, `atingiu_break_even(110.1, 100, 120, BUY) is True`, `calc_lote_risco` respeita `min_lot`, `max_lot`, `step_lot`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `PYTHONPATH=. python -m pytest tests/test_fimathe.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'prado_linux.fimathe'`).

- [ ] **Step 3: Implement `prado_linux/fimathe.py`**

Implementar todas as dataclasses, enums e funções puras listadas em Interfaces, usando `ZoneInfo("America/Sao_Paulo")` e aritmética pura Python.

- [ ] **Step 4: Run tests to verify they pass**

Run: `PYTHONPATH=. python -m pytest tests/test_fimathe.py -v`
Expected: PASS (todos os testes verdes).

- [ ] **Step 5: Commit**

```bash
git add prado_linux/fimathe.py tests/test_fimathe.py
git commit -m "feat(fimathe): add pure deterministic Fimathe core and unit tests"
```

---

### Task 2: Leitura OHLC e `amend_position_sltp` na cTrader e Modo Simulação

**Files:**
- Modify: `prado_linux/ctrader_client.py` (perto de `get_historical_ticks` linha 1405 e `close_position`)
- Modify: `prado_linux/engine.py` (métodos do conector `get_ohlc_bars` e `amend_position_sltp`)
- Test: `tests/test_fimathe_ctrader.py`

**Interfaces:**
- Consumes: `OhlcBar` de `prado_linux.fimathe`, `PT_GET_TRENDBARS_REQ (2137)`, `PT_AMEND_POSITION_SLTP_REQ (2110)`
- Produces:
  - `CTraderClient.get_ohlc_bars(self, symbol: str, count: int = 100, granularity: int = 900, end: int | None = None) -> list[OhlcBar]`
  - `CTraderClient.amend_position_sltp(self, position_id: str, stop_loss: float | None = None, take_profit: float | None = None) -> tuple[bool, str]`
  - `PradoHftEngine.get_ohlc_bars(self, symbol: str, count: int = 100, granularity: int = 900) -> list[OhlcBar]` (com cache por `(symbol, granularity)` válido até o próximo fechamento de barra)
  - `PradoHftEngine.amend_position_sltp(self, ticket: str | int, stop_loss: float | None = None, take_profit: float | None = None) -> tuple[bool, str]` (suporta `CTRADER_CLOUD` e `SIMULATION`)

- [ ] **Step 1: Write failing tests in `tests/test_fimathe_ctrader.py`**

Testar com mock de `_send_rpc` no `CTraderClient` e no `PradoHftEngine`:
- `test_get_ohlc_bars_decodes_trendbar_deltas`: payload com `low`, `deltaOpen`, `deltaHigh`, `deltaClose`, `utcTimestampInMinutes` decodificado corretamente com `digits=5` em `OhlcBar` ordenados cronologicamente.
- `test_amend_position_sltp_sends_2110`: envia `PT_AMEND_POSITION_SLTP_REQ (2110)` com `ctidTraderAccountId`, `positionId` e `stopLoss` / `takeProfit`.
- `test_engine_get_ohlc_bars_caches_until_next_bar`: duas chamadas dentro da mesma janela de `granularity` fazem apenas 1 RPC.
- `test_engine_simulation_amend_position_sltp_updates_sl`: em `SIMULATION`, atualiza `sl` da posição em `self._sim_positions`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `PYTHONPATH=. python -m pytest tests/test_fimathe_ctrader.py -v`
Expected: FAIL (`AttributeError` para `get_ohlc_bars` / `amend_position_sltp`).

- [ ] **Step 3: Implement `get_ohlc_bars` & `amend_position_sltp` in `ctrader_client.py` and `engine.py`**

- Em `ctrader_client.py`: implementar `get_ohlc_bars` reusando `TRENDBAR_PERIOD_BY_GRANULARITY` e `decode_price`, e `amend_position_sltp` enviando `PT_AMEND_POSITION_SLTP_REQ (2110)`.
- Em `engine.py`: adicionar cache `_ohlc_cache: dict[tuple[str, int], tuple[int, list[OhlcBar]]]` em `get_ohlc_bars` + fallback de agregação de ticks no modo `SIMULATION`, e `amend_position_sltp` roteando entre `_client.amend_position_sltp` e `_sim_positions`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `PYTHONPATH=. python -m pytest tests/test_fimathe_ctrader.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add prado_linux/ctrader_client.py prado_linux/engine.py tests/test_fimathe_ctrader.py
git commit -m "feat(ctrader): add OHLC bar decoding, bar cache, and amend_position_sltp (2110)"
```

---

### Task 3: Registro do Template `FIMATHE_CHANNEL` e Persistência em `create_bot`

**Files:**
- Modify: `prado_linux/config.py:78-161`
- Modify: `prado_linux/engine.py:1640-1740` (`create_bot`)
- Test: `tests/test_fimathe_integration.py`

**Interfaces:**
- Consumes: `MATH_BOT_TEMPLATES`
- Produces:
  - Template `FIMATHE_CHANNEL` em `MATH_BOT_TEMPLATES` (`operation_mode="FIMATHE"`)
  - Campos persistidos no bot: `fimathe_channel_mode`, `fimathe_lookback_n`, `fimathe_mediana_block`, `fimathe_manual_high`, `fimathe_manual_low`, `fimathe_tol_pct`, `fimathe_use_kid`, `fimathe_kid_atr_mult`, `fimathe_tp_mult`, `fimathe_extra_stop_pts`, `fimathe_use_be`, `fimathe_be_ratio`, `fimathe_risk_mode`, `fimathe_risk_pct`, `fimathe_timeframe_sec`, `fimathe_hora_ini`, `fimathe_min_ini`, `fimathe_hora_fim`, `fimathe_min_fim`, `fimathe_spread_max_pts`, `fimathe_max_gap_atr_mult`.

- [ ] **Step 1: Write failing tests in `tests/test_fimathe_integration.py`**

Testar:
- `test_fimathe_template_registered_in_math_bot_templates`: `FIMATHE_CHANNEL` presente com `operation_mode == "FIMATHE"`.
- `test_create_bot_persists_fimathe_fields_with_defaults`: `engine.create_bot({"symbol": "EURUSD", "bot_template_id": "FIMATHE_CHANNEL", "fimathe_channel_mode": "MEDIANA"})` salva os defaults corretos e respeita overrides.

- [ ] **Step 2: Run tests to verify they fail**

Run: `PYTHONPATH=. python -m pytest tests/test_fimathe_integration.py -v`
Expected: FAIL.

- [ ] **Step 3: Update `prado_linux/config.py` and `prado_linux/engine.py`**

Adicionar `FIMATHE_CHANNEL` ao `MATH_BOT_TEMPLATES` e persistir/normalizar os campos `fimathe_*` em `create_bot`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `PYTHONPATH=. python -m pytest tests/test_fimathe_integration.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add prado_linux/config.py prado_linux/engine.py tests/test_fimathe_integration.py
git commit -m "feat(config): register FIMATHE_CHANNEL template and bot persistence"
```

---

### Task 4: Execução Ao Vivo (`_evaluate_fimathe_bot`) e Backtest OHLC (`_run_single_backtest_locked`)

**Files:**
- Modify: `prado_linux/engine.py` (`_evaluate_fimathe_bot`, loop de bots ~3495, `_run_single_backtest_locked` ~2325)
- Test: `tests/test_fimathe_integration.py`

**Interfaces:**
- Consumes: `prado_linux.fimathe`, `get_ohlc_bars`, `amend_position_sltp`
- Produces:
  - `PradoHftEngine._evaluate_fimathe_bot(self, bot: dict[str, Any], last_price: float, spread_pts: float, positions: list[dict[str, Any]], risk_locked: bool) -> list[dict[str, Any]]`
  - Suporte `op_mode == "FIMATHE"` em `_run_single_backtest_locked`

- [ ] **Step 1: Write failing tests in `tests/test_fimathe_integration.py`**

Testar:
- `test_live_fimathe_syncs_open_position_on_restart`: com posição aberta existente para o bot, `_evaluate_fimathe_bot` muda estado para `EM_POSICAO` e não envia nova ordem.
- `test_live_fimathe_triggers_0x0_break_even_once`: quando preço atinge 50% do TP, chama `amend_position_sltp` uma única vez com `stop_loss=entry_price`.
- `test_live_fimathe_non_repaint_evaluates_once_per_closed_bar`: duas chamadas com o mesmo `bars[-1].time_msc` não reavaliam a máquina de estados.
- `test_live_fimathe_converts_pts_using_symbol_digits`: `spread_max_pts=30` em `digits=5` (`0.00030`) bloqueia quando spread é `0.00050` e libera quando `0.00020`.
- `test_backtest_fimathe_uses_ohlc_and_conservative_0x0`: backtest em série OHLC sintética dispara entrada na quebra da ZN, move SL ao `0x0` e aplica desempate conservador (`SL` antes de `0x0`, `0x0` antes de `TP` na mesma barra).

- [ ] **Step 2: Run tests to verify they fail**

Run: `PYTHONPATH=. python -m pytest tests/test_fimathe_integration.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `_evaluate_fimathe_bot` and backtest support in `prado_linux/engine.py`**

- Integrar `_evaluate_fimathe_bot` no loop de avaliação de bots (ao lado de `GRID_LINEAR_HFT`).
- Garantir atualização de `bot["last_signal"]`, `bot["last_regime"]` e estado resumido (`fimathe_state`, `fimathe_channel_low`, `fimathe_channel_high`, `fimathe_be_applied`) para exibição na UI.
- Implementar ramo `op_mode == "FIMATHE"` em `_run_single_backtest_locked` usando `get_ohlc_bars` (ou barras OHLC sintetizadas dos ticks quando em simulação offline).

- [ ] **Step 4: Run tests to verify they pass**

Run: `PYTHONPATH=. python -m pytest tests/test_fimathe_integration.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add prado_linux/engine.py tests/test_fimathe_integration.py
git commit -m "feat(engine): add live Fimathe execution, 0x0 break-even, and OHLC backtest"
```

---

### Task 5: Frontend React UI & Verificação Final (Coverage >= 80% + Build)

**Files:**
- Modify: `frontend/src/utils/labels.ts`
- Modify: `frontend/src/App.tsx` (criação/edição de robô e formulário de backtest quando `FIMATHE_CHANNEL`)
- Modify: `frontend/src/components/BotCardGrid.tsx` (exibição de estado/canal Fimathe no card)

**Interfaces:**
- Consumes: campos `fimathe_*` da API de criação/listagem de bots e backtest.

- [ ] **Step 1: Atualizar `frontend/src/utils/labels.ts`**

Adicionar `FIMATHE: 'Fimathe (Canal & ZN)'` ao mapa de rótulos de `operation_mode`.

- [ ] **Step 2: Atualizar `frontend/src/App.tsx` e `frontend/src/components/BotCardGrid.tsx`**

- Em `App.tsx`: adicionar estado e bloco condicional para `botTemplateId === 'FIMATHE_CHANNEL'` (e no backtest quando `btTemplateId === 'FIMATHE_CHANNEL'`) com Timeframe, Modo de Canal (`ROLLING_HL` / `MEDIANA` / `MANUAL`), Topo/Fundo manual, Lookback `N`, KID + multiplicador ATR, Janela BRT, Break-Even `0x0`, Modo de Risco (`FIXED_LOT` / `RISK_PCT`) e Spread/Extra Stop em pontos (`10^-digits`).
- Em `BotCardGrid.tsx`: exibir badge discreto com `fimathe_state` (`IDLE` / `ARMADO` / `EM_POSICAO` / `0x0`) quando `operation_mode === 'FIMATHE'`.

- [ ] **Step 3: Build do Frontend**

Run: `cd frontend && npm run build`
Expected: `tsc -b && vite build` concluído sem erros, gerando `prado_linux/static/`.

- [ ] **Step 4: Verificação completa da suíte de testes e cobertura (>= 80%)**

Run: `PYTHONPATH=. python -m pytest tests --cov=prado_linux --cov-fail-under=80`
Expected: Todos os testes passando e cobertura total >= 80%.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/utils/labels.ts frontend/src/App.tsx frontend/src/components/BotCardGrid.tsx prado_linux/static/
git commit -m "feat(ui): add FIMATHE_CHANNEL configuration controls and card status"
```
