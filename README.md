# Binance Futures New Listings Bot v2

This bot detects new Binance Futures listings using the official API and executes mock trades with Telegram notifications. It is designed to be lightweight, avoiding web scraping and CAPTCHA issues by relying solely on the `exchangeInfo` endpoint.

## Features

- **Official API**: Uses Binance Futures `exchangeInfo` to detect new symbols.
- **Mock Trading**: Simulates entries, Take Profit (TP), and Stop Loss (SL) execution.
- **Telegram Notifications**: Sends alerts for new listings and trade updates.
- **State Persistence**: Tracks known symbols in `known_futures_symbols.json` to avoid duplicate alerts.
- **Configurable**: customizable leverage, trade size, and risk parameters via environment variables.

## Prerequisites

- Python 3.7+
- A Telegram Bot Token (optional, for notifications)

## Installation

1.  Clone this repository or download the script.
2.  Install the required dependencies:

    ```bash
    pip install -r requirements.txt
    ```

    *Note: `telbotHari` is referenced as a local module for Telegram notifications. Ensure you have this module or modify the code to use a standard library like `python-telegram-bot` if needed.*

## Configuration

You can configure the bot using environment variables. Create a `.env` file or set them in your shell.

| Variable | Default | Description |
| :--- | :--- | :--- |
| `TELEGRAM_BOT_TOKEN` | `""` | Your Telegram Bot Token (from BotFather). |
| `TELEGRAM_CHAT_ID` | `""` | Your Telegram Chat ID (user or group ID). |
| `INITIAL_CAPITAL` | `100` | Initial capital in USDT. Used only if no balance state exists. |
| `LEVERAGE` | `5` | Leverage to use for the mock trade. |
| `TAKE_PROFIT_PCT` | `0.10` | Take Profit percentage (e.g., 0.10 = 10%). |
| `STOP_LOSS_PCT` | `0.03` | Stop Loss percentage (e.g., 0.03 = 3%). |
| `SIDE` | `BUY` | Direction of the trade (`BUY` or `SELL`). |
| `POLL_SECONDS` | `120` | How often to check for new listings (in seconds). |
| `PRICE_POLL_SEC` | `3` | How often to check price during a trade (in seconds). |
| `MAX_HOLD_SEC` | `5400` | Max duration to hold a mock trade (seconds). Default 90 mins. |
| `DEBUG` | `0` | Set to `1` to enable debug logging. |

## Telegram Setup

To receive notifications, you need to create a Telegram bot and get your Chat ID.

1.  **Create a Bot**:
    - Open Telegram and search for **@BotFather**.
    - Send the command `/newbot`.
    - Follow the instructions to name your bot.
    - You will receive a **HTTP API Token**. This is your `TELEGRAM_BOT_TOKEN`.

2.  **Get your Chat ID**:
    - Start a chat with your new bot (click "Start").
    - Visit this URL in your browser (replace `<YOUR_BOT_TOKEN>` with your actual token):
      `https://api.telegram.org/bot<YOUR_BOT_TOKEN>/getUpdates`
    - Send a message to your bot (e.g., "hello").
    - Refresh the browser page. Look for the `"chat":{"id":123456789...}` field in the JSON response.
    - This number is your `TELEGRAM_CHAT_ID`.

3.  **Configure the Bot**:
    - Set the `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` environment variables before running the script.

## Deployment to Render

You can easily deploy this bot to [Render](https://render.com) as a **Background Worker**.

1.  **Fork/Push this Repo**: Ensure this code is in a GitHub/GitLab repository.
2.  **Create a New Web Service**:
    - Go to the Render Dashboard.
    - Click **New +** -> **Blueprint**.
    - Connect your repository.
    - Render will automatically detect the `render.yaml` file.
3.  **Configure Environment Variables**:
    - You will be prompted to input your `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
    - You can also adjust other variables like `INITIAL_CAPITAL` or `LEVERAGE`.
4.  **Persistent Storage**:
    - The `render.yaml` configures a small disk (`bot-state`) mounted at `/opt/render/project/src/data`.
    - **IMPORTANT**: You must modify the code slightly to save the JSON files to this path, OR just accept that the state (balance/known symbols) will be lost if the worker restarts without a disk.
    - *Recommendation*: For a simple free-tier deployment without a disk, just know that `known_futures_symbols.json` and `balance_state.json` will reset on every deploy.

## Usage

Run the bot locally using Python:

```bash
python binance_futures_bot_v2.py
```

### First Run
On the first run, the bot will fetch all currently active USDT-margined perpetual contracts and save them to `known_futures_symbols.json`. It will **not** trigger alerts for these existing symbols.

### Subsequent Runs
The bot will load the known symbols from the file. Any symbol found in the API that is *not* in the file will be treated as a **New Listing**.

## How It Works

1.  **Initialization**: Loads known symbols from `known_futures_symbols.json`.
2.  **Polling**: Every `POLL_SECONDS`, it queries `https://fapi.binance.com/fapi/v1/exchangeInfo`.
3.  **Detection**: It compares the current list of "TRADING" status USDT-Perpetual contracts against the known list.
4.  **Action**:
    - If a new symbol is found, it sends a Telegram alert.
    - It immediately starts a **Mock Trade** thread.
    - It adds the new symbol to the known list and saves it.
5.  **Mock Trade Logic**:
    - Calculates quantity based on `USDT_NOTIONAL` and `LEVERAGE`.
    - Monitors the price every `PRICE_POLL_SEC`.
    - Exits if `TAKE_PROFIT_PCT` or `STOP_LOSS_PCT` is hit, or if `MAX_HOLD_SEC` elapses.

## Files

- `binance_futures_bot_v2.py`: Main bot script.
- `known_futures_symbols.json`: (Auto-generated) Stores the list of known symbols.
- `requirements.txt`: Python dependencies.
