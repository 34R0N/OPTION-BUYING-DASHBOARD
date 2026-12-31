# OPTION-BUYING-DASHBOARD

NIFTY options trading dashboard with one-click call and put buttons, multi broker workspaces, AI market analysis, strategies and risk controls. Paper trading only.

A NIFTY options paper trading workstation. FastAPI backend, Next.js interface, and a local SQLite database. It buys calls and puts on paper only: no code in this repository sends an order to a broker.

## Start it

Install these two first:

- [Python](https://www.python.org/downloads/) 3.12 or later. On Windows, tick **Add python.exe to PATH** in the installer.
- [Node.js](https://nodejs.org) 22 or later.

Then choose **Code**, **Download ZIP** on this page and unzip it.

### Windows

1. Open the unzipped folder, the one that holds `start-windows.bat`.
2. Double-click `start-windows.bat`. If Windows warns about an unknown publisher, choose **Run**, or **More info** and then **Run anyway**.

### Mac

1. Open the **Terminal** app.
2. Type `cd `, with a space after it, drag the unzipped folder into the window and press Return.
3. Run:

       bash run-local.sh

### Linux

1. Open a terminal in the unzipped folder.
2. Run:

       bash run-local.sh

### On every system

The first start takes a few minutes. When you see "Uvicorn running", open http://localhost:8000 and choose a password. The app starts on simulated prices, labelled SIMULATED on every screen. Keep the window open while you use the app, and press Ctrl+C in it to stop.

**Another port.** Set it once and it is remembered. Mac and Linux: `PORT=8090 bash run-local.sh`. Windows, in Command Prompt inside the folder: `set PORT=8090`, then `start-windows.bat`.

**Update.** Stop the app, copy the new files over the old folder and start it again. The screens rebuild by themselves. Your password, keys and trades stay in the `data` folder.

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

Each button has a private trigger address (Execution Panel, Settings, Show trigger address). A POST to it presses the button. Add `{"id": "..."}` to make retries safe. TradingView cannot reach `localhost`: you need an HTTPS tunnel or server, then set the `PUBLIC_URL` and `ALLOWED_HOSTS` environment variables when you start the app.

A button can also notify a URL of yours after each paper trade. That is off by default. The request says `"mode": "PAPER"`, but a bridge that ignores this could place a real order, so never point it at a live one.

## Keep your keys private

- Enter broker and AI keys only in the app. They are encrypted and stored in the `data` folder on your computer, and sent only to the service they belong to.
- `data` holds both the encrypted keys and `master.key`, which unlocks them. Never upload or share that folder. `.gitignore` keeps it out of Git, but GitHub's drag-and-drop upload ignores `.gitignore`.
- If a key ever leaks, revoke it at the broker or AI provider. Deleting the file from GitHub is not enough.

## How it behaves

- **Seven buttons.** Call and put, each ITM, ATM and OTM, plus SQUARE OFF ALL. ITM and OTM are one strike away until you change them in the button's settings.
- **One way in.** Buttons, webhooks, strategies and the ticket all call `Engine.submit`, which checks data freshness, market hours and every risk limit under one lock.
- **SQUARE OFF ALL** closes both workspaces at current prices. **Emergency stop (hold)** is separate: it stops trading, then closes everything, at the last known price if needed, and marks such trades.
- **Honest data.** A failed broker feed shows DOWN and blocks entries. It never falls back to the simulator. Simulated and market-data trades have separate accounts and reports.
- **Fills.** Buys fill at the ask and sells at the bid, plus slippage. A stop that gaps fills at the bid.
- **LLMs** get only a read-only snapshot. Strike, premium and cited data are checked against that snapshot. Broker figures are included only where you switch it on.
- **Secrets** are encrypted with `master.key` in the `data` folder. Back up the whole folder: without it, saved keys cannot be read.

## Keep up to date

- `backend/app/clock.py`: NSE holidays, entered through 2027.
- Settings, Trading costs: statutory rates, entered as of April 2026.

## Layout

Larger setups can use PostgreSQL and Redis by setting `DATABASE_URL` and `REDIS_URL`. Neither is needed.

    start.py                    sets everything up and starts the app
    backend/app/engine.py       risk checks, paper fills, exits
    backend/app/market.py       feed state, freshness, reconnection
    backend/app/brokers/        one file per broker, listed in registry.py
    backend/app/llm/            provider adapters, snapshot, consensus
    backend/app/strategies.py   rules and the strategy runner
    backend/app/webhooks.py     the seven buttons
    frontend/app/               one folder per page

Tests: `cd backend && pip install -r requirements.txt -r requirements-dev.txt && pytest`

This is a practice tool, not investment advice.
