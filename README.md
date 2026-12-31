# OPTION-BUYING-DASHBOARD

NIFTY options trading dashboard with one-click call and put buttons, multi broker workspaces, AI market analysis, strategies and risk controls. Paper trading only.

A NIFTY options paper trading workstation. FastAPI backend, Next.js interface, PostgreSQL, Redis. It buys calls and puts on paper only: no code in this repository sends an order to a broker.

## Start it

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/).

    docker compose up -d --build

Open http://localhost:8000 and choose a password. The app starts on simulated prices, labelled SIMULATED on every screen.

Without Docker, `bash run-local.sh` runs one process on SQLite (Python 3.12+, Node 22). To use another port, start it once with `PORT=8090 bash run-local.sh`; it is remembered.

To update, copy the new files over the old folder and run the same start command. The screens rebuild by themselves, and without Docker your data stays in the `data` folder. With Docker, your data stays in two Docker volumes. Stop with `docker compose down`. `docker compose down -v` deletes it.

## Connect real data

1. Open **Broker Connections**, choose a broker for a workspace and save its keys.
2. For Upstox and Zerodha, register the redirect URL shown there in your broker's developer console, then use **Sign in**. For Dhan, paste an access token.
3. When the light is green, choose **Use for market data**.

| Broker | Account | Market data | Notes |
|---|---|---|---|
| Dhan | Yes | Yes, with live index ticks | Needs the Data API subscription. Chain refreshes about every 3 seconds |
| Upstox | Yes | Yes, polled | |
| Zerodha Kite | Yes | Yes, with live index ticks | Sends no Greeks or change in OI. Greeks are computed here, change in OI stays empty |
| Other (REST) | Yes, best effort | No | You give the paths and auth header |

Broker tokens last about a day, so expect to sign in each morning.

## Alerts from outside

Each button has a private trigger address (Execution Panel, Settings, Show trigger address). A POST to it presses the button. Add `{"id": "..."}` to make retries safe. TradingView cannot reach `localhost`: you need an HTTPS tunnel or server, then set `PUBLIC_URL` and `ALLOWED_HOSTS` in `.env`.

A button can also notify a URL of yours after each paper trade. That is off by default. The request says `"mode": "PAPER"`, but a bridge that ignores this could place a real order, so never point it at a live one.

## Keep your keys private

- Enter broker and AI keys only in the app. They are encrypted and stored in the `data` folder (or the Docker volume) on your computer, and sent only to the service they belong to.
- `data` holds both the encrypted keys and `master.key`, which unlocks them. Never upload or share that folder. `.gitignore` keeps it out of Git, but GitHub's drag-and-drop upload ignores `.gitignore`.
- If a key ever leaks, revoke it at the broker or AI provider. Deleting the file from GitHub is not enough.

## How it behaves

- **Seven buttons.** Call and put, each ITM, ATM and OTM, plus SQUARE OFF ALL. ITM and OTM are one strike away until you change them in the button's settings.
- **One way in.** Buttons, webhooks, strategies and the ticket all call `Engine.submit`, which checks data freshness, market hours and every risk limit under one lock.
- **SQUARE OFF ALL** closes both workspaces at current prices. **Emergency stop (hold)** is separate: it stops trading, then closes everything, at the last known price if needed, and marks such trades.
- **Honest data.** A failed broker feed shows DOWN and blocks entries. It never falls back to the simulator. Simulated and market-data trades have separate accounts and reports.
- **Fills.** Buys fill at the ask and sells at the bid, plus slippage. A stop that gaps fills at the bid.
- **LLMs** run in a separate worker with a read-only snapshot. Strike, premium and cited data are checked against that snapshot. Broker figures are included only where you switch it on.
- **Secrets** are encrypted with `master.key` in the `appdata` volume. Back it up with the database: without it, saved keys cannot be read.

## Keep up to date

- `backend/app/clock.py`: NSE holidays, entered through 2027.
- Settings, Trading costs: statutory rates, entered as of April 2026.

## Layout

    backend/app/engine.py       risk checks, paper fills, exits
    backend/app/market.py       feed state, freshness, reconnection
    backend/app/brokers/        one file per broker, listed in registry.py
    backend/app/llm/            provider adapters, snapshot, consensus
    backend/app/strategies.py   rules and the strategy runner
    backend/app/webhooks.py     the seven buttons
    frontend/app/               one folder per page

Tests: `cd backend && pip install -r requirements.txt -r requirements-dev.txt && pytest`

This is a practice tool, not investment advice.
