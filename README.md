# OPTION-BUYING-DASHBOARD

NIFTY options trading dashboard with one-click call and put buttons, multi broker workspaces, AI market analysis, strategies and risk controls. The app itself trades on paper only.

A NIFTY options paper trading workstation. FastAPI backend, Next.js interface, and a local SQLite database. It buys calls and puts on paper only and has no live trading mode. Buttons can call a webhook address you add. If that address belongs to a broker's automation, it can place real orders: read [Trigger a FYERS automation](#trigger-a-fyers-automation-real-money) first.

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

A button can also send a POST request to a URL of yours after each paper trade. That is off by default. The request says `"mode": "PAPER"`, but the other end can ignore that and place a real order.

## Trigger a FYERS automation (real money)

> **Warning: this can place real orders with real money.** FYERS runs whatever steps you put in the automation. It has no paper mode ([FYERS staff, November 2026](https://fyers.in/community/t/feature-request-thread-requesting-native-forward-testing-paper-trading/25203)). This app does not check, limit or track those orders, and this setup has not been tested with a FYERS account.

[FYERS Automate](https://fyers.in/automate) can start an automation when its webhook URL is called:

1. In FYERS Automate, create one automation for each button you want to use. Start it with a **Webhook** trigger and copy the URL it gives you.
2. Add the steps to run after the trigger. For a first try, use only **Mobile Notification** or **Mail Alert**, so that no order is placed.
3. Start the automation in FYERS.
4. In this app, open **Execution Panel**, then **Settings** on the matching button. Paste the URL into **Webhook URL to notify**, turn on **Send a PAPER notification to this URL on each press**, and save.
5. Press the button. Check that the paper trade shows in the app, and that the alert arrives and the run shows in FYERS.
6. Only when you are ready to trade real money, change the FYERS steps to **Place Order** and start with one lot.

Know this before you use it for real orders:

- **The contract and quantity come from FYERS.** The app sends its own strike, lots and price in the request, but FYERS does not document using them. What you set in the FYERS step is what gets ordered, and it may differ from the strike shown on the button.
- **Simulated prices still trigger it.** A press calls the URL even when the app shows SIMULATED. An outside alert that presses the button does too.
- **The app's exits do not reach FYERS.** Its stop loss, target, trailing stop, risk shutdown, single-position Exit and **Emergency stop** close paper trades only. Set real exits inside FYERS.
- **SQUARE OFF ALL closes nothing in FYERS by itself.** It needs its own FYERS automation with a **Square Off** step, and its URL on that button. FYERS can close only the positions opened by that same automation, or [every position in your account](https://support.fyers.in/portal/en/kb/articles/how-does-square-off-work-for-closing-positions-from-this-automation-or-across-the-account), including trades you made by hand. The app does not call the URL if it could not close every paper trade.
- **The figures stay on paper.** Profit, loss and positions here do not show what FYERS filled. Check real trades in FYERS.
- **One call may work only once.** FYERS says an automation continues [once per run](https://support.fyers.in/portal/en/kb/articles/how-does-a-webhook-trigger-work-and-when-should-i-use-it), so you may have to start it again before the next press.
- **To close real trades quickly, use FYERS directly.** Do not rely on this app for it.

FYERS staff say the webhook is [called with a POST request](https://fyers.in/community/t/how-to-trigger-automation-webhook-url-from-fyers-api/22384), which is what the app sends. We found no FYERS documentation on the request format, security checks or call limits. The app's **Test** button sends a different kind of request (HEAD), so it does not prove that the automation will run.

Treat the webhook URL like a password: anyone who has it can start your automation. Never put it in this repository, an issue or a screenshot. The app stores it encrypted.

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
