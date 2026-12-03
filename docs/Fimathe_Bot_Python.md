# Fimathe + Automação em Python (Bot Agnóstico de Corretora)

> Documento de base de conhecimento e especificação técnica para o desenvolvimento de um robô de trading em **Python 3.11+** que opera a metodologia **Fimathe** de forma independente do MetaTrader 5.
> Projeto: **QuantixFimathe (Python)**. Versão do doc: `0.1` — Status: **Especificação para implementação**.

---

## Sumário

1. [Visão geral](#1-visão-geral)
2. [Origem e contexto](#2-origem-e-contexto)
3. [Glossário e conceitos](#3-glossário-e-conceitos)
4. [Regras operacionais (base determinística)](#4-regras-operacionais-base-determinística)
5. [Variações modernas da Fimathe](#5-variações-modernas-da-fimathe)
6. [Mercados e horários](#6-mercados-e-horários)
7. [Abordagens de automação](#7-abordagens-de-automação)
8. [Especificação técnica do Bot (Python)](#8-especificação-técnica-do-bot-python)
9. [Backtest e validação](#9-backtest-e-validação)
10. [Desafios, riscos e limitações](#10-desafios-riscos-e-limitações)
11. [Roadmap de desenvolvimento](#11-roadmap-de-desenvolvimento)
12. [Referências](#12-referências)

---

## 1. Visão geral

A **Fimathe** é uma metodologia de análise gráfica e *day trade* criada pelo trader brasileiro **Marcelo Ferreira** (**FI**bonacci + **MATHE**mática). A proposta é operar com **gráfico limpo (sem indicadores tradicionais)**, usando *price action*, **ciclos de preço** e **matemática/probabilidade** para marcar regiões de compra e venda.

Na sua forma original, a metodologia é **discricionária**. O objetivo deste projeto é implementar em **Python puro** um motor **determinístico, testável com `pytest` e *non-repaint*** com todas as funcionalidades consolidadas no núcleo **QuantixFimathe**, porém **desacoplado de qualquer corretora** via adaptadores plugáveis (CCXT/Cripto, Deriv WebSocket, B3, Forex/CFD ou Backtester offline).

---

## 2. Origem e contexto

- **Criador:** Marcelo Ferreira (Cataguases/MG), foco original em Forex e Ouro.
- **Princípio central:** a Fimathe é aplicável a qualquer série de preços (cripto, índices, commodities, câmbio, minicontratos).
- **Postura de engenharia:** qualquer taxa de acerto divulgada no mercado deve ser tratada com ceticismo; a estratégia só deve ir para capital real após **backtest evento-a-evento** e **paper trading** auditável por logs.

---

## 3. Glossário e conceitos

| Termo | Definição |
|---|---|
| **Tendência (LTA/LTB)** | Direção macro a partir da posição do preço em relação à linha média (`midline`) do canal. |
| **Canal de Referência** | Zona formada entre topo (`high`) e fundo (`low`) relevantes — a "régua" de preço. |
| **Zona Neutra (ZN)** | Faixa interna do canal (**35% a 65%**) onde **não se abre entrada**; o rompimento dela dispara a operação. |
| **Subciclo / Expansão** | Projeção da altura do canal usada como alvo (`TP = 2× altura`) e gatilho de proteção (`0x0` em `1×`). |
| **Ponto de reversão (SL)** | Stop técnico sempre **fora do canal** (abaixo do fundo na compra, acima do topo na venda). |
| **0x0 (Break-Even)** | Ao atingir o **1º subciclo** (`1× altura`, metade do caminho até o TP), mover o stop para o preço de entrada. |
| **KID** | Fatiamento ao meio (`50%`) de canais largos demais (acima de `N × ATR(14)`), mantendo a metade ativa do preço. |
| **Virada de Mão / PCM / Hat Trick / C1–C3** | Variações avançadas da Fimathe (fora do núcleo inicial; plugáveis após validação do MVP). |

---

## 4. Regras operacionais (base determinística)

### 4.1 Modos de definição do Canal de Referência
O motor suporta **3 modos selecionáveis** via configuração:

1. **Automático — Máxima e Mínima (`ROLLING_HL`):**
   - `high = max(high[-N:])` e `low = min(low[-N:])` usando **apenas velas fechadas** (`N = 50` padrão).
2. **Automático — Mediana em blocos (`MEDIANA`):**
   - Divide as `N` velas fechadas em blocos (ex.: `10` velas), calcula `high - low` de cada bloco, extrai a **mediana** dessas amplitudes como altura do canal e ancora no ponto médio do bloco mais recente (evita distorção por pavios isolados).
3. **Manual (`MANUAL`):**
   - Recebe `topo` e `fundo` explícitos (via arquivo de configuração, CLI ou UI) e calcula `midline` e `ZN` sobre esses níveis.

### 4.2 Fatiamento KID (opcional, ativo por padrão)
- Nos modos automáticos, se `canal.altura > kid_atr_mult * ATR(14)` (padrão `8.0`):
  - Se `close[-1] >= canal.midline` → subcanal = `[midline, high]`.
  - Se `close[-1] < canal.midline` → subcanal = `[low, midline]`.
  - Recalcula `altura`, `midline` e `ZN` sobre o subcanal (`fatiado = True`).

### 4.3 Máquina de estados (*non-repaint*, *one-shot*)
Avaliada **apenas na abertura de nova vela fechada**:

- **`IDLE` (`AGUARDANDO`):**
  - Se `preco <= canal.low + tol` (`tol = tol_pct * canal.altura`, padrão `5%`) → **`ARMADO` (`COMPRA`)**.
  - Se `preco >= canal.high - tol` → **`ARMADO` (`VENDA`)**.
- **`ARMADO`:**
  - Para `COMPRA`: se `preco >= canal.zn_high` → **`DISPARO_COMPRA`** (`EM_POSICAO`); se `preco < canal.low - tol` → **`INVALIDADO`** (volta a `IDLE`).
  - Para `VENDA`: se `preco <= canal.zn_low` → **`DISPARO_VENDA`** (`EM_POSICAO`); se `preco > canal.high + tol` → **`INVALIDADO`** (volta a `IDLE`).
- **`EM_POSICAO`:**
  - *One-shot*: não abre nova entrada enquanto houver posição aberta no símbolo. Ao fechar, retorna a `IDLE`.

### 4.4 Saída, Risco e Proteção 0x0
- **Risco por operação:** `risco_pct` sobre o `equity` da conta (padrão `2.0%`).
- **Tamanho da posição:** `lote = risco_financeiro / (stop_dist_points * valor_do_ponto_por_lote)`, respeitando `volume_min`, `volume_max` e `volume_step` da corretora.
- **Stop Loss (`SL`):** `canal.low - extra_stop` (compra) ou `canal.high + extra_stop` (venda), validado contra `min_stop_distance` da corretora.
- **Take Profit (`TP`):** `entrada ± 2.0 * canal.altura`.
- **Break-Even (`0x0`):** monitorado em tempo real (a cada *tick* ou atualização de preço); ao atingir `50%` da distância até o `TP` (`|TP - entrada| * 0.5`), move o `SL` para `entrada`.

---

## 5. Variações modernas da Fimathe

Planejadas como **módulos futuros** após validação do núcleo:
- **Filtro de Tendência Macro (HTF)** usando `TrendEngine` em timeframe superior (ex.: análise no H1, execução no M15).
- **Trailing Stop por Subciclos** (degraus após o `0x0`).
- **Virada de Mão**, **PCM**, **Hat Trick** e **Teoria dos Ciclos**.

---

## 6. Mercados e horários

- **Fuso horário nativo:** o Python usa **`zoneinfo("America/Sao_Paulo")`** (`UTC-3`) nativamente da biblioteca padrão (`Python 3.9+`), sem depender de fuso horário do servidor da corretora.
- **Janela padrão:** `08:00` às `20:00` (BRT), com suporte completo a **janelas que cruzam a meia-noite** (ex.: `22:00` às `06:00`).
- **Ativos suportados:** qualquer ativo que forneça velas OHLCV e execução via `BrokerAdapter` (Ouro/Forex, Cripto via CCXT, Deriv Multipliers/CFD, B3).

---

## 7. Abordagens de automação

Diferente do MQL5 (onde o EA vive dentro do terminal MT5), em Python o bot é um processo independente com **separação estrita** entre:

1. **Núcleo puro (`core/`):** funções puras e determinísticas que recebem arrays/structs (`numpy` / `dataclasses`) e retornam sinais/valores — **zero chamadas de rede ou I/O**, testáveis em milissegundos com `pytest`.
2. **Adaptador de corretora (`adapters/`):** interface única (`Protocol` / `ABC`) traduzindo ordens e cotações para a API escolhida (Backtester, CCXT, Deriv, etc.).
3. **Orquestrador (`runner.py`):** loop assíncrono (`asyncio`) ou por evento de fechamento de candle + monitoramento de `0x0` em tempo real.

---

## 8. Especificação técnica do Bot (Python)

### 8.1 Stack recomendada

- **Linguagem:** Python `3.11+`
- **Tipagem e modelos:** `dataclasses` ou `pydantic` (`v2`) + `enum.Enum`
- **Cálculo numérico / indicadores:** `numpy` (arrays de `high`, `low`, `close` e cálculo de `ATR(14)` sem dependência pesada obrigatória; `pandas` opcional para backtest/CSV)
- **Horários / Fuso:** `datetime` + `zoneinfo.ZoneInfo("America/Sao_Paulo")` (nativo)
- **Concorrência / WebSocket:** `asyncio` + `httpx` / `websockets` (conforme adaptador)
- **Testes:** `pytest` + `pytest-cov`
- **Logs e CLI/Painel:** `logging` estruturado (JSON/console) + `rich` (HUD ao vivo no terminal, opcional)

### 8.2 Estrutura de diretórios sugerida

```text
quantix_fimathe/
├── pyproject.toml
├── quantix_fimathe/
│   ├── __init__.py
│   ├── types.py              # Enums (Direction, Trend, ChannelMode, CycleState, SmEvent) e dataclasses (Channel, Position, BotConfig)
│   ├── channel_engine.py     # calc_rolling_hl, calc_mediana, calc_manual, aplicar_kid
│   ├── trend_engine.py       # classificar_tendencia (preco vs midline)
│   ├── state_machine.py      # CycleStateMachine (IDLE -> ARMADO -> EM_POSICAO, one-shot)
│   ├── risk_manager.py       # normalizar_volume, calc_lote, calc_sl, calc_tp, nivel_break_even, ajustar_stop_minimo
│   ├── filters.py            # dentro_da_janela (suporta virada de dia), spread_ok, gap_violento, agora_brt
│   ├── logger.py             # logger auditável (stdout + arquivo rotativo)
│   ├── hud.py                # painel opcional no terminal (rich) espelhando o HUD do MT5
│   ├── runner.py             # orquestração (on_tick / on_new_bar + gerenciar_break_even)
│   └── adapters/
│       ├── base.py           # BrokerAdapter (ABC / Protocol)
│       ├── backtest.py       # simulador offline (CSV/Parquet/tick)
│       └── paper.py          # simulador em tempo real com preços reais sem dinheiro real
└── tests/
    ├── test_channel_engine.py
    ├── test_trend_engine.py
    ├── test_state_machine.py
    ├── test_risk_manager.py
    ├── test_filters.py
    └── test_runner_e2e.py
```

### 8.3 Contrato do Adaptador de Corretora (`adapters/base.py`)

```python
from typing import Protocol
from ..types import Candle, Tick, AccountInfo, Position, SymbolSpec, Direction

class BrokerAdapter(Protocol):
    def get_symbol_spec(self, symbol: str) -> SymbolSpec: ...
    def get_candles(self, symbol: str, timeframe: str, count: int) -> list[Candle]: ...  # mais antiga -> mais recente (fechadas)
    def get_tick(self, symbol: str) -> Tick: ...
    def get_account(self) -> AccountInfo: ...
    def get_open_position(self, symbol: str, magic: int) -> Position | None: ...
    def send_order(self, symbol: str, direction: Direction, volume: float, sl: float, tp: float, magic: int) -> bool: ...
    def modify_sl_tp(self, position_id: str, sl: float, tp: float) -> bool: ...
```

> **Convenção de arrays:** índice `0` = barra mais antiga, índice `-1` = última barra fechada (mesma convenção do núcleo MQL5).

### 8.4 Fluxo principal (`runner.py`)

```python
# 1) A cada tick / atualização de preço:
if config.usar_break_even:
    gerenciar_break_even(adapter, config)

# 2) Apenas quando fechar uma nova barra (non-repaint):
if not nova_barra_fechada(candles):
    return

atr_atual = calc_atr(candles[:-1], period=14)
canal = calcular_canal(config, candles[:-1], atr_atual)  # Rolling H/L, Mediana ou Manual (+ KID)

if not dentro_da_janela(agora_brt(), config.hora_ini, config.min_ini, config.hora_fim, config.min_fim):
    return
if not spread_ok(tick.spread_points, config.spread_max):
    return
if config.max_gap_atr_mult > 0 and gap_violento(candles[-1].open, candles[-2].close, atr_atual, config.max_gap_atr_mult):
    return

pos = adapter.get_open_position(config.symbol, config.magic)
if pos is None:
    if sm.estado == CycleState.EM_POSICAO:
        sm.on_position_closed()
    evento = sm.update(candles[-1].open, canal, config.tolerancia_toque)
    if evento in (SmEvent.DISPARO_COMPRA, SmEvent.DISPARO_VENDA):
        # calcula SL, TP, lote (ajustado ao min_stop_distance) e envia ordem
        ...
```

### 8.5 Regras de segurança / boas práticas
- Avaliar entradas **apenas na abertura de barra fechada** (*non-repaint*).
- **Uma entrada por ciclo** (*one-shot*).
- Validar `volume_min`, `volume_max`, `volume_step` e `min_stop_distance` antes de enviar qualquer ordem.
- Sincronizar estado caso o bot seja reiniciado com uma posição já aberta na conta (leitura via `get_open_position`).
- **Logs auditáveis** em todas as decisões (disparo, bloqueio por filtro, erro de ordem, ativação de 0x0).

---

## 9. Backtest e validação

1. **Testes unitários (`pytest`):** validar 100% dos motores puros (`channel_engine`, `trend_engine`, `state_machine`, `risk_manager`, `filters`) com arrays sintéticos antes de rodar em dados reais.
2. **Backtest offline (`adapters/backtest.py`):** rodar sobre histórico OHLCV/tick sem *look-ahead bias* (garantindo que a barra `t` só enxerga barras `<= t-1`).
3. **Paper trading (`adapters/paper.py`):** rodar em tempo real com cotações ao vivo e saldo simulado por algumas semanas.
4. **Métricas obrigatórias:** winrate, payoff, drawdown máximo, fator de lucro, nº de trades/dia e impacto de *spread/slippage*.

---

## 10. Desafios, riscos e limitações

- **Latência e reconexão:** diferente do terminal MT5, um processo Python precisa tratar quedas de WebSocket/API, *rate limits* e reconexão automática sem duplicar ordens.
- **Sincronização de barras:** garantir relógio alinhado com o fechamento oficial do candle da corretora escolhida.
- **Sem garantia de lucro:** a automação executa com disciplina as regras da Fimathe e o risco de `2%`, mas não elimina períodos de *drawdown*.

---

## 11. Roadmap de desenvolvimento

| Fase | Entrega | Critério de conclusão |
|---|---|---|
| **0. Especificação** | Este documento (`Fimathe_Bot_Python.md`) | Aprovado |
| **1. Núcleo + Testes** | `types`, `channel_engine`, `trend_engine`, `state_machine`, `risk_manager`, `filters` + `pytest` | 100% dos testes unitários passando |
| **2. Backtester** | `adapters/backtest.py` + leitura de CSV/Parquet + relatório de métricas | Backtest sem *look-ahead* reproduzível |
| **3. Runner + HUD/Logs** | `runner.py`, `logger.py`, `hud.py` (`rich`), modo `paper` | Roda em tempo real em conta simulada |
| **4. Adaptador Real** | Implementação da API alvo (ex.: CCXT, Deriv, B3) | Ordens, SL/TP e 0x0 validados em conta demo/teste |
| **5. Produção** | Execução monitorada com capital pequeno | Logs e métricas estáveis |

---

## 12. Referências

- Especificação irmã (MetaTrader 5 / MQL5): [Fimathe_EA_MetaTrader5.md](file:///c:/Users/JoseSoares/Documents/QuantixFimathe/docs/Fimathe_EA_MetaTrader5.md)
- Tokens visuais da marca: [tokens.md](file:///c:/Users/JoseSoares/Documents/QuantixFimathe/docs/brand/tokens.md)
- Metodologia original **Fimathe**: Marcelo Ferreira.
