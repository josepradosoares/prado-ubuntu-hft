# Design Doc: Estratégia Fimathe Nativa no Prado Ubuntu HFT (`FIMATHE_CHANNEL`)

> **Data:** 2026-12-03
> **Referência funcional:** `docs/Fimathe_Bot_Python.md` (v0.1 — núcleo determinístico)
> **Status:** Rascunho para revisão (Builder Check + Design Review Gate)

---

## 1. Intenção e Por Quê

Implementar a metodologia **Fimathe** (Marcelo Ferreira) de forma **determinística, *non-repaint* e testável** diretamente dentro do **Quantix Terminal HFT (`prado_linux/`)**, permitindo criar robôs Fimathe na UI, rodar backtests e operar ao vivo via **cTrader Open API** (além do modo `SIMULATION`), sem manter um projeto paralelo desconectado.

---

## 2. Objetivos, Não-Objetivos e Anti-Objetivos

### Objetivos
- **Núcleo puro (`prado_linux/fimathe.py`):** implementar os 3 modos de Canal de Referência (`ROLLING_HL`, `MEDIANA`, `MANUAL`), Zona Neutra (35%–65%), fatiamento **KID** baseado em `ATR(14)`, máquina de estados *one-shot* (`IDLE → ARMADO → EM_POSICAO`), filtro de janela horária em `America/Sao_Paulo` (com virada de meia-noite), filtro de spread e filtro de gap violento.
- **Execução ao vivo & `0x0` (Break-Even):** avaliar entradas **apenas no fechamento de vela OHLC** (*non-repaint*), abrir posição com SL/TP técnicos (`TP = 2× altura`) e monitorar `0x0` (`50%` da distância até o TP) em tempo real para mover o SL ao preço de entrada via `PT_AMEND_POSITION_SLTP_REQ (2110)`.
- **Backtest integrado:** suportar `FIMATHE_CHANNEL` no backtester existente (`engine.py`), incluindo simulação de `0x0` sem *look-ahead bias*.
- **UI React:** expor os parâmetros Fimathe condicionalmente na criação/edição de robôs e no backtest (padrão já usado em `GRID_LINEAR_HFT`).

### Não-Objetivos (fora desta entrega)
- Variações avançadas da Seção 5 de `docs/Fimathe_Bot_Python.md` (Filtro HTF multi-timeframe, Trailing Stop por subciclos, Virada de Mão, PCM, Hat Trick, C1–C3).
- Adaptadores para outras corretoras além da cTrader / `SIMULATION` (CCXT, Deriv, B3).
- Pacote standalone separado `quantix_fimathe/` com CLI `rich`.

### Anti-Objetivos
- Avaliar rompimentos intrabarra (*repaint*) antes do fechamento do candle.
- Abrir múltiplas posições simultâneas no mesmo ciclo (*one-shot* violado).
- Violar qualquer regra de `.agent/rules/ctrader-api.md` (ex.: fallback silencioso `DEMO → REAL`, reenvio cego de ordem após timeout, ou exceder 5 req/s em `GetTrendbars`).

---

## 3. Restrições e Conformidade

1. **cTrader Open API (`.agent/rules/ctrader-api.md`):**
   - Transporte exclusivo via WebSocket JSON porta `5036` (`wss://demo.ctraderapi.com:5036` ou `wss://live.ctraderapi.com:5036`).
   - Escala de preços `100_000`; volumes em centicents respeitando `lotSize`, `minVolume`, `maxVolume`, `stepVolume`.
   - Ordens `MARKET` (`orderType = 1`) usam `relativeStopLoss` e `relativeTakeProfit` respeitando `slDistance` / `tpDistance`.
   - Rate limit de histórico (`PT_GET_TRENDBARS_REQ = 2137`): máximo `5 req/s` — o motor deve cachear velas por `(symbol, granularity)` e só buscar quando um novo candle fechar.
2. **Qualidade e Testes (`AGENTS.md` / `.coverage-thresholds.json`):**
   - TDD obrigatório e cobertura mínima de **80%** (`PYTHONPATH=. python -m pytest tests --cov=prado_linux --cov-fail-under=80`).
   - Build frontend verificado (`cd frontend && npm run build`).

---

## 4. Abordagens Consideradas

1. **Abordagem 1 (Escolhida): Núcleo puro em `prado_linux/fimathe.py` + Integração nativa em `config.py`, `ctrader_client.py`, `engine.py` e `frontend/src/`**
   - *Prós:* Zero I/O no núcleo matemático (testes em ms); aproveita infraestrutura cTrader, autenticação, logs, `risk_locked`, `SIMULATION`, backtest e UI do Quantix Terminal HFT.
   - *Contras:* Requer adicionar `get_ohlc_bars` e `amend_position_sltp` no conector e campos condicionais no React.
2. **Abordagem 2 (Descartada): Estratégia Python Customizada (`DEFAULT_PYTHON_STRATEGY_TEMPLATE`)**
   - *Por que não serve:* o sandbox AST recebe apenas preços de fechamento/ticks, não mantém estado entre velas (`IDLE → ARMADO → EM_POSICAO`) e não possui hook para `amend_position_sltp` (`0x0`).

---

## 5. Arquitetura e Design Detalhado

### 5.1 Núcleo Puro (`prado_linux/fimathe.py`)
Módulo sem dependências de rede ou estado global:
- **Tipos (`dataclasses` / `Enum`):**
  - `ChannelMode`: `ROLLING_HL`, `MEDIANA`, `MANUAL`
  - `CycleState`: `IDLE`, `ARMADO`, `EM_POSICAO`
  - `Direction`: `BUY`, `SELL`
  - `SmEvent`: `NONE`, `ARMADO_COMPRA`, `ARMADO_VENDA`, `INVALIDADO`, `DISPARO_COMPRA`, `DISPARO_VENDA`
  - `OhlcBar(time_msc, open, high, low, close, volume)`
  - `Channel(high, low, midline, zn_low, zn_high, altura, fatiado)`
  - `FimatheConfig` (parâmetros com defaults de `docs/Fimathe_Bot_Python.md`: `channel_mode="ROLLING_HL"`, `lookback_n=50`, `mediana_block_size=10`, `manual_high=0.0`, `manual_low=0.0`, `zn_low_pct=0.35`, `zn_high_pct=0.65`, `tol_pct=0.05`, `use_kid=True`, `kid_atr_mult=8.0`, `atr_period=14`, `tp_mult=2.0`, `extra_stop_pts=0.0`, `use_break_even=True`, `be_trigger_ratio=0.5`, `risk_mode="FIXED_LOT"`, `risk_pct=2.0`, `hora_ini=8`, `min_ini=0`, `hora_fim=20`, `min_fim=0`, `spread_max_pts=0.0`, `max_gap_atr_mult=0.0`, `timeframe_sec=900`).
- **Funções puras:**
  - `calc_atr(bars: Sequence[OhlcBar], period: int = 14) -> float`
  - `calc_rolling_hl(bars: Sequence[OhlcBar], n: int = 50) -> Channel`
  - `calc_mediana(bars: Sequence[OhlcBar], n: int = 50, block_size: int = 10) -> Channel`
  - `calc_manual(high: float, low: float) -> Channel`
  - `aplicar_kid(channel: Channel, last_close: float, atr: float, mult: float = 8.0) -> Channel`
  - `dentro_da_janela(now_brt: datetime, hora_ini: int, min_ini: int, hora_fim: int, min_fim: int) -> bool` (usando `zoneinfo.ZoneInfo("America/Sao_Paulo")`, suportando virada de dia).
  - `gap_violento(curr_open: float, prev_close: float, atr: float, max_mult: float) -> bool`
  - `spread_ok(spread_pts: float, spread_max: float) -> bool`
  - `nivel_break_even(entry: float, tp: float, direction: Direction, ratio: float = 0.5) -> float` e `atingiu_break_even(price: float, entry: float, tp: float, direction: Direction, ratio: float = 0.5) -> bool`.
  - `calc_lote_risco(equity: float, risk_pct: float, sl_dist_price: float, lot_value_per_price_unit: float, min_lot: float, max_lot: float, step_lot: float) -> float`.
- **Máquina de estados (`CycleStateMachine`):**
  - `state`, `armed_direction`, `last_bar_ts_msc`, `break_even_applied`.
  - `update(bar_open: float, channel: Channel, tol_pct: float = 0.05) -> SmEvent`: implementa exatamente as transições `IDLE → ARMADO → DISPARO_*` / `INVALIDADO` descritas na Seção 4.3 de `docs/Fimathe_Bot_Python.md`.
  - `on_position_closed()` retorna o estado para `IDLE` e limpa `armed_direction` e `break_even_applied`.

### 5.2 Template e Persistência (`prado_linux/config.py`)
- Adicionar `FIMATHE_CHANNEL` em `MATH_BOT_TEMPLATES`:
  - `template_id`: `"FIMATHE_CHANNEL"`
  - `name`: `"7. Fimathe — Canal de Referência & Zona Neutra (0x0)"`
  - `operation_mode`: `"FIMATHE"`
  - Parâmetros default Fimathe espelhando `FimatheConfig`.
- `engine.py` (`upsert_bot`) persiste os campos Fimathe no registro do bot (`config.json`) com validação e defaults seguros.

### 5.3 Extensões no Cliente cTrader e Conector (`prado_linux/ctrader_client.py` & `prado_linux/engine.py`)
- **`CTraderClient.get_ohlc_bars(symbol: str, count: int = 100, granularity: int = 900) -> list[OhlcBar]`:**
  - Reutiliza `PT_GET_TRENDBARS_REQ (2137)` e decodifica `low`, `deltaOpen`, `deltaHigh`, `deltaLow` (0), `deltaClose` usando `decode_price(..., digits)`.
  - Cache em memória no conector por `(symbol, granularity)` válido até o próximo fechamento de candle (evita estourar o limite de `5 req/s`).
- **`CTraderClient.amend_position_sltp(position_id: str, stop_loss: float | None = None, take_profit: float | None = None) -> tuple[bool, str]`:**
  - Envia `PT_AMEND_POSITION_SLTP_REQ (2110)` com `ctidTraderAccountId`, `positionId` (int), `stopLoss` e/ou `takeProfit` (preços absolutos codificados ou float conforme contrato Open API — o implementador deve seguir a codificação de preço do `ctrader_client.py`).
- **Modo `SIMULATION` (`engine.py`):**
  - `get_ohlc_bars`: agrega ticks simulados em `OhlcBar` para a granularidade configurada.
  - `amend_position_sltp`: atualiza `sl` da posição em `self._sim_positions`.

### 5.4 Loop de Execução e Backtest (`prado_linux/engine.py`)
- **Ao vivo (`_evaluate_fimathe_bot`):**
  1. Mantém um `CycleStateMachine` por `bot_id` em memória (`self._fimathe_states: dict[str, CycleStateMachine]`).
  2. Sincroniza posição aberta do bot (por `bot_name` / `comment` / `symbol`); se existir posição aberta, força `sm.state = EM_POSICAO` (recuperação após restart) e monitora `0x0` a cada tick. Quando `atingiu_break_even(...)` for verdadeiro e `not sm.break_even_applied`, chama `amend_position_sltp(ticket, stop_loss=entry_price)` e marca `sm.break_even_applied = True`.
  3. Quando não há posição aberta: se `sm.state == EM_POSICAO`, chama `sm.on_position_closed()`.
  4. Obtém `bars = get_ohlc_bars(symbol, count=lookback_n + 20, granularity=timeframe_sec)`. Usa apenas velas fechadas (`bars[:-1]` para canal/ATR e a vela recém-fechada / abertura atual `bars[-1].open` conforme convenção *non-repaint* da Seção 8.4), disparando a avaliação da `CycleStateMachine` **uma única vez por `bar_ts_msc` novo**.
  5. Aplica filtros (`dentro_da_janela`, `spread_ok`, `gap_violento`). Se `DISPARO_COMPRA` ou `DISPARO_VENDA`, calcula `sl_dist`, `tp_dist = 2.0 * canal.altura`, lote (fixo `lot_size` ou por `risk_pct`), e envia ordem via `open_order(...)`.
- **Backtest (`run_backtest`):**
  - Quando `op_mode == "FIMATHE"` ou `template_id == "FIMATHE_CHANNEL"`: utiliza diretamente velas OHLC históricas via `get_ohlc_bars` (`PT_GET_TRENDBARS_REQ`, ou agregação sintética no modo `SIMULATION`) na granularidade escolhida, avalia `CycleStateMachine` apenas em fechamento de barra (sem *look-ahead*) e simula o `0x0` com desempate conservador intrabarra (**SL inicial** antes de **gatilho 0x0**, e **0x0** antes de **TP** dentro da mesma barra).

### 5.5 Frontend (`frontend/src/`)
- `frontend/src/utils/labels.ts`: mapear `FIMATHE: 'Fimathe (Canal & ZN)'`.
- `frontend/src/App.tsx`: quando `botTemplateId === 'FIMATHE_CHANNEL'` (e no formulário de backtest quando `btTemplateId === 'FIMATHE_CHANNEL'`), exibir os campos: Timeframe, Modo de Canal (`ROLLING_HL` / `MEDIANA` / `MANUAL`), Topo/Fundo manual (quando `MANUAL`), Lookback `N`, KID ativo + multiplicador ATR, Janela BRT (`hora_ini:min_ini` – `hora_fim:min_fim`), Break-Even `0x0` ativo, e Modo de Risco (`FIXED_LOT` ou `RISK_PCT`).
- `frontend/src/components/BotCardGrid.tsx`: exibir badge/resumo do estado Fimathe (`IDLE` / `ARMADO` / `EM_POSICAO`, canal e `0x0`) no card do robô.

---

## 6. O que fica a cargo do implementador
- Detalhes exatos de layout/CSS dos campos Fimathe no modal React, respeitando o tema atual.
- Mapeamento interno de payload do `PT_AMEND_POSITION_SLTP_REQ (2110)` caso a cTrader exija `stopLoss` em float vs inteiro escalado (verificar no `ctrader_client.py` / resposta `2124` de posições).
- Organização dos testes em `tests/test_fimathe.py` e `tests/test_fimathe_integration.py`.

---

## 7. Ledger de Premissas

### Confirmed
- **A1.** Integrar nativamente no `prado_linux/` usando a cTrader Open API e a UI React existentes — *confirmado pelo usuário ("sim isso mesmo faz a sua recomendação da forma do que ja esta configurado o projeto")*.
- **A2.** Escopo inicial cobre o núcleo determinístico (Seção 4 de `Fimathe_Bot_Python.md`: 3 modos de canal, KID, máquina de estados *one-shot*, SL/TP `2×`, `0x0` em `50%` e filtros BRT/spread/gap), deixando variações da Seção 5 para fase futura — *aprovado pelo usuário ("aprovado")*.
- **A3.** Dimensionamento de posição suportando `lot_size` fixo (padrão atual do terminal) ou `%` de risco sobre equity (`2.0%` padrão do doc) — *aprovado pelo usuário ("aprovado")*.
- **A4.** Backtest da Fimathe usa diretamente velas OHLC via `get_ohlc_bars` (`PT_GET_TRENDBARS_REQ`) com desempate conservador intrabarra para o `0x0` (`SL` antes de `0x0`, `0x0` antes de `TP`) — *confirmado pelo usuário ("sim")*.
- **A5.** `spread_max_pts` e `extra_stop_pts` são expressos em pontos da corretora (`10^-digits`) e convertidos em delta de preço usando `digits` do símbolo — *confirmado pelo usuário ("sim")*.

### Assumptions (unconfirmed)
- *Nenhuma premissa crítica pendente.*
