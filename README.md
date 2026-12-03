# 🏛️ Quantix / Prado Institutional HFT — Ubuntu Server (cTrader Open API Edition)

Plataforma em **Python 3.11+ & React/TypeScript** para **Servidor Ubuntu**, com **Painel Web Institucional**, **Integração OAuth 2.0 & Cofre de Contas cTrader (Demo & Real)**, **Frota de Robôs Quantitativos & Price Action**, **Backtester Tick-a-Tick / OHLC** e **Gestão Multi-usuário (Supabase / SaaS)** — sem MetaTrader, sem Docker/Wine e via WebSocket JSON oficial da **cTrader Open API** (`wss://demo.ctraderapi.com:5036` e `wss://live.ctraderapi.com:5036`).

---

## ✨ Recursos da Plataforma

- **Conexão Direta cTrader Open API (Porta 5036)**: lê spots Bid/Ask reais, trendbars OHLC históricos (`2137`), saldo, altera SL/TP em posições abertas (`2110`) e executa ordens a mercado (`2106`) em **Lotes (Forex, Metais, Índices e Cripto)** com Stop Loss e Take Profit relativos obrigatórios e encerramento imediato.
- **Autenticação OAuth 2.0 cTID & Cofre de Contas (`Contas cTrader`)**: conecte seu `Client ID` e `Client Secret` de `https://openapi.ctrader.com/apps`, autorize com 1 clique via OAuth (ou cole seu token do Playground), sincronize suas contas Demo/Real e alterne entre elas com 1 clique.
- **HTTPS Automático (Nginx + Let's Encrypt)**: `install.sh` configura proxy reverso Nginx, emite certificado SSL para `paineljose.duckdns.org` (ou variável `PRADO_DOMAIN`) e redireciona automaticamente acessos via HTTP, IP direto ou porta `8080` para `https://paineljose.duckdns.org`.
- **Motor Quantitativo & Estratégias Nativas (`MATH_BOT_TEMPLATES`):**
  1. `WALL_STREET_HYBRID_BOTH` — Híbrido Institucional (Tendência VWAP + Reversão $\pm 2\sigma$)
  2. `FIX_VWAP_TREND_TRAIN` — Seguidor de Fluxo VWAP
  3. `HFT_MEAN_REVERSION_2SIGMA` — Reversão à Média $\pm 2\sigma$
  4. `ULTRA_SCALPER_ZSCORE_BURST` — Explosão de Agressão (Scalping Estatístico Curto)
  5. `STAT_ARB_CORRELATION_BASKET` — Arbitragem Estatística & Correlação de Cesta
  6. `GRID_LINEAR_HFT` — Gradiente Linear (Grade Escalonada Compra / Venda / Ambos)
  7. `FIMATHE_CHANNEL` — **Fimathe** determinística *non-repaint* em velas OHLC fechadas: Canal de Referência (`ROLLING_HL`, `MEDIANA`, `MANUAL`), Zona Neutra (`35%–65%`), fatiamento **KID** (`ATR(14)`), máquina de estados *one-shot* (`IDLE → ARMADO → EM_POSICAO`), janela `America/Sao_Paulo`, proteção **0x0 (Break-Even)** em `50%` do alvo e backtest OHLC.
- **Modelos Customizados & News Scout:** construtor visual com 21 indicadores, editor de estratégias Python (`evaluate(prices, ticks, params)`), calendário econômico com escudo automático 3★ e análise de notícias com IA (`News Scout`).

---

## 🗂️ Estrutura do Projeto

- `prado_linux/`: backend Python (`web_app.py`, `engine.py`, `ctrader_client.py`, `config.py`, `fimathe.py`, `flow_math.py`, `indicators.py`, `news_scout.py`, `saas_store.py`, `supabase_store.py`, `auth.py`, `static/`).
- `frontend/`: interface React 18 + TypeScript + Vite + Tailwind CSS + Lightweight Charts (compilada para `prado_linux/static/`).
- `tests/`: suíte `pytest` (130 testes automatizados, cobertura mínima configurada de 80%).
- `docs/`: especificações técnicas e planos (incluindo `docs/Fimathe_Bot_Python.md`).

---

## 🧪 Desenvolvimento, Testes e Build

```bash
# Testes backend + verificação de cobertura (>= 80%)
PYTHONPATH=. python -m pytest tests --cov=prado_linux --cov-fail-under=80

# Build do frontend (gera prado_linux/static/)
cd frontend && npm run build
```

---

## 🐧 Como Instalar no Servidor Ubuntu (Instalação Limpa)

```bash
git clone https://github.com/josepradosoares/prado-ubuntu-hft.git
cd prado-ubuntu-hft
chmod +x install.sh update.sh
sudo ./install.sh
```

## 🔄 Como Atualizar o Servidor Ubuntu Existente

Se o projeto já está clonado no servidor Ubuntu, execute na pasta do projeto (preserva `.env` e `data/*.json`):

```bash
sudo ./update.sh
```

Ou, se ainda estiver na versão antiga sem `update.sh`, execute:

```bash
git pull origin main && chmod +x install.sh update.sh && sudo ./update.sh
```

Depois de concluir, abra no navegador:
- **URL Principal (HTTPS):** `https://paineljose.duckdns.org`
- **Redirect URI (para cadastrar em `https://openapi.ctrader.com/apps`):** `https://paineljose.duckdns.org/api/ctrader/oauth/callback`
- **Usuário:** `admin`
- **Senha:** `prado2026`
