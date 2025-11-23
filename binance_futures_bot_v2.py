#!/usr/bin/env python3
"""
Binance Futures New Listings Bot v2
====================================
Detects new Binance Futures listings using the official API (exchangeInfo)
and executes mock trades with Telegram notifications.

Features:
- No web scraping / CAPTCHA issues
- Uses official Binance Futures API
- Detects new symbols by polling exchangeInfo
- Mock trading with TP/SL
- Telegram notifications
- Persistent state tracking
"""

import os
import sys
import time
import math
import json
import pathlib
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Set
import requests
from apscheduler.schedulers.background import BackgroundScheduler

# Telegram Config
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "8552865098:AAFvd6BcUwa-GT-IwFUyzYSaUe7bIWthq-I")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "6814663743")


# =========================
# CONFIG
# =========================
INITIAL_CAPITAL = float(os.getenv("INITIAL_CAPITAL", "100")) # Starting capital if no state found
LEVERAGE = int(os.getenv("LEVERAGE", "20"))
TAKE_PROFIT_PCT = float(os.getenv("TAKE_PROFIT_PCT", "0.10"))  # 10% TP
STOP_LOSS_PCT = float(os.getenv("STOP_LOSS_PCT", "0.03"))     # 3% SL
SIDE = os.getenv("SIDE", "BUY").upper()
POLL_SECONDS = int(os.getenv("POLL_SECONDS", "120"))           # Check every 120 seconds
PRICE_POLL_SEC = int(os.getenv("PRICE_POLL_SEC", "3"))
MAX_HOLD_SEC = int(os.getenv("MAX_HOLD_SEC", str(90*60)))     # 90 minutes max hold
DEBUG = os.getenv("DEBUG", "0") == "1"

# API endpoints
FUTURES_API_BASE = "https://fapi.binance.com/fapi/v1"
FUTURES_EXCHANGE_INFO = f"{FUTURES_API_BASE}/exchangeInfo"
FUTURES_PREMIUM_INDEX = f"{FUTURES_API_BASE}/premiumIndex"

# Data directory setup
# On Render, we use the mounted disk at /opt/render/project/src/data
# Locally, we use the current directory
RENDER_DATA_PATH = pathlib.Path("/opt/render/project/src/data")
if RENDER_DATA_PATH.exists():
    DATA_DIR = RENDER_DATA_PATH
    if DEBUG:
        print(f"[CONFIG] Using persistent data directory: {DATA_DIR}")
else:
    DATA_DIR = pathlib.Path(".")
    if DEBUG:
        print(f"[CONFIG] Using local data directory: {DATA_DIR}")

# State file to track known symbols
STATE_FILE = DATA_DIR / "known_futures_symbols.json"
# State file to track balance
BALANCE_FILE = DATA_DIR / "balance_state.json"

# Session
SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
})
REQUEST_TIMEOUT = 15

# =========================
# Telegram notify
# =========================
def send_telegram_message(msg: str):
    """Send message via Telegram API"""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": msg,
        "parse_mode": "HTML"
    }
    try:
        requests.post(url, json=payload, timeout=10)
    except Exception as e:
        print(f"[TEL ERR] Failed to send message: {e}")

def notify(msg: str):
    """Send message via Telegram and print to console"""
    print(msg)
    send_telegram_message(msg)

# =========================
# State management
# =========================
def load_known_symbols() -> Set[str]:
    """Load previously known symbols from state file"""
    if STATE_FILE.exists():
        try:
            with open(STATE_FILE, 'r') as f:
                data = json.load(f)
                return set(data.get("symbols", []))
        except Exception as e:
            print(f"[STATE LOAD ERR] {e}")
    return set()

def save_known_symbols(symbols: Set[str]):
    """Save known symbols to state file"""
    try:
        with open(STATE_FILE, 'w') as f:
            json.dump({
                "symbols": sorted(list(symbols)),
                "last_updated": datetime.now(timezone.utc).isoformat()
            }, f, indent=2)
    except Exception as e:
        print(f"[STATE SAVE ERR] {e}")

def load_balance() -> float:
    """Load current balance from state file"""
    if BALANCE_FILE.exists():
        try:
            with open(BALANCE_FILE, 'r') as f:
                data = json.load(f)
                return float(data.get("balance", INITIAL_CAPITAL))
        except Exception as e:
            print(f"[BALANCE LOAD ERR] {e}")
    return INITIAL_CAPITAL

def save_balance(balance: float):
    """Save current balance to state file"""
    try:
        with open(BALANCE_FILE, 'w') as f:
            json.dump({
                "balance": balance,
                "last_updated": datetime.now(timezone.utc).isoformat()
            }, f, indent=2)
    except Exception as e:
        print(f"[BALANCE SAVE ERR] {e}")

# =========================
# Binance Futures API
# =========================
def get_all_futures_symbols() -> Dict[str, dict]:
    """
    Fetch all active Futures symbols from Binance exchangeInfo API.
    Returns dict: {symbol: {status, onboardDate, contractType, ...}}
    """
    try:
        r = SESSION.get(FUTURES_EXCHANGE_INFO, timeout=REQUEST_TIMEOUT)
        r.raise_for_status()
        data = r.json()
        
        # Filter for PERPETUAL contracts with USDT settlement
        symbols = {}
        for sym_info in data.get("symbols", []):
            symbol = sym_info["symbol"]
            # Only track USDT-margined perpetual contracts
            if (sym_info.get("contractType") == "PERPETUAL" and
                sym_info.get("quoteAsset") == "USDT" and
                sym_info.get("status") == "TRADING"):
                symbols[symbol] = {
                    "status": sym_info.get("status"),
                    "onboardDate": sym_info.get("onboardDate"),
                    "contractType": sym_info.get("contractType"),
                    "baseAsset": sym_info.get("baseAsset"),
                    "quoteAsset": sym_info.get("quoteAsset"),
                }
        
        if DEBUG:
            print(f"[API] Found {len(symbols)} PERPETUAL USDT contracts")
        
        return symbols
    except Exception as e:
        print(f"[API ERR] Failed to fetch exchangeInfo: {e}")
        return {}

def detect_new_listings(known_symbols: Set[str]) -> list[str]:
    """
    Compare current symbols with known symbols to detect new listings.
    Returns list of newly added symbols.
    """
    current_symbols = get_all_futures_symbols()
    current_set = set(current_symbols.keys())
    
    new_symbols = current_set - known_symbols
    
    if new_symbols:
        print(f"🆕 Detected {len(new_symbols)} new Futures symbol(s): {sorted(new_symbols)}")
    
    return sorted(list(new_symbols))

# =========================
# Futures price + sizing
# =========================
def get_mark_price(symbol: str) -> Optional[float]:
    """Get current mark price for a symbol"""
    try:
        r = SESSION.get(FUTURES_PREMIUM_INDEX, params={"symbol": symbol}, timeout=8)
        r.raise_for_status()
        return float(r.json()["markPrice"])
    except Exception as e:
        print(f"[PRICE ERR] {symbol}: {e}")
        return None

def get_filters(symbol: str) -> tuple[float, float]:
    """Get tick size and step size for a symbol"""
    try:
        r = SESSION.get(FUTURES_EXCHANGE_INFO, timeout=10)
        r.raise_for_status()
        info = r.json()
        
        sym_info = next((s for s in info["symbols"] if s["symbol"] == symbol), None)
        if not sym_info:
            raise ValueError(f"Symbol {symbol} not found")
        
        price_filter = next(f for f in sym_info["filters"] if f["filterType"] == "PRICE_FILTER")
        lot_filter = next(f for f in sym_info["filters"] if f["filterType"] == "LOT_SIZE")
        
        return float(price_filter["tickSize"]), float(lot_filter["stepSize"])
    except Exception as e:
        print(f"[FILTERS ERR] {symbol}: {e}")
        return 0.01, 0.001  # fallback defaults

def round_to_step(value: float, step: float) -> float:
    """Round value down to nearest step"""
    return math.floor(value / step) * step

def qty_from_notional(symbol: str, notional_usdt: float, leverage: int) -> Optional[float]:
    """Calculate quantity from notional value"""
    try:
        _, step = get_filters(symbol)
        price = get_mark_price(symbol)
        if not price:
            return None
        
        raw_qty = notional_usdt * leverage / price
        qty = max(round_to_step(raw_qty, step), step)
        return qty
    except Exception as e:
        print(f"[QTY ERR] {symbol}: {e}")
        return None

# =========================
# Mock trading
# =========================
def mock_entry_and_monitor(symbol: str):
    """Execute mock entry and monitor for TP/SL"""
    notify(f"🎯 Starting mock trade for {symbol}...")
    
    # Wait a bit for initial volatility to settle (optional)
    time.sleep(10)
    
    try:
        entry_price = get_mark_price(symbol)
        if not entry_price:
            notify(f"[PRICE ERR] Could not get entry price for {symbol}")
            return
    except Exception as e:
        notify(f"[ENTRY ERR] {symbol}: {e}")
        return
    
    current_balance = load_balance()
    qty = qty_from_notional(symbol, current_balance, LEVERAGE)
    if not qty:
        notify(f"[QTY ERR] Could not calculate quantity for {symbol}")
        return
    
    # Calculate TP and SL
    if SIDE == "BUY":
        tp_price = entry_price * (1 + TAKE_PROFIT_PCT)
        sl_price = entry_price * (1 - STOP_LOSS_PCT)
    else:
        tp_price = entry_price * (1 - TAKE_PROFIT_PCT)
        sl_price = entry_price * (1 + STOP_LOSS_PCT)
    
    notify(
        f"🧪 MOCK ENTRY\n"
        f"Symbol: {symbol}\n"
        f"Side: {SIDE}\n"
        f"Leverage: x{LEVERAGE}\n"
        f"Balance: ${current_balance:.2f}\n"
        f"Entry Mark: {entry_price:.6f}\n"
        f"Qty: {qty}\n"
        f"Notional: ${current_balance * LEVERAGE:.2f}\n"
        f"TP: {tp_price:.6f} (+{TAKE_PROFIT_PCT*100:.2f}%)\n"
        f"SL: {sl_price:.6f} (-{STOP_LOSS_PCT*100:.2f}%)"
    )
    
    start = time.time()
    last_price_log = time.time()
    
    while (time.time() - start) < MAX_HOLD_SEC:
        time.sleep(PRICE_POLL_SEC)
        
        try:
            current_price = get_mark_price(symbol)
            if not current_price:
                continue
        except Exception as e:
            print(f"[PRICE WARN] {e}")
            continue
        
        # Log price every 60 seconds
        if DEBUG and (time.time() - last_price_log) >= 60:
            pnl_pct = ((current_price - entry_price) / entry_price) * 100 * LEVERAGE
            if SIDE == "SELL":
                pnl_pct = -pnl_pct
            print(f"[{symbol}] Price: {current_price:.6f}, PnL: {pnl_pct:+.2f}%")
            last_price_log = time.time()
        
        # Check TP
        if (SIDE == "BUY" and current_price >= tp_price) or (SIDE == "SELL" and current_price <= tp_price):
            pnl_pct = TAKE_PROFIT_PCT * LEVERAGE * 100
            pnl_usdt = current_balance * (pnl_pct / 100)
            new_balance = current_balance + pnl_usdt
            save_balance(new_balance)
            
            elapsed = time.time() - start
            notify(
                f"🏁 MOCK TP HIT\n"
                f"Symbol: {symbol}\n"
                f"Exit Price: {current_price:.6f}\n"
                f"PnL: +{pnl_pct:.2f}% on margin\n"
                f"PnL USDT: +${pnl_usdt:.2f}\n"
                f"New Balance: ${new_balance:.2f}\n"
                f"Duration: {int(elapsed)}s"
            )
            return
        
        # Check SL
        if (SIDE == "BUY" and current_price <= sl_price) or (SIDE == "SELL" and current_price >= sl_price):
            pnl_pct = -STOP_LOSS_PCT * LEVERAGE * 100
            pnl_usdt = current_balance * (pnl_pct / 100)
            new_balance = current_balance + pnl_usdt
            save_balance(new_balance)
            
            elapsed = time.time() - start
            notify(
                f"🛑 MOCK SL HIT\n"
                f"Symbol: {symbol}\n"
                f"Exit Price: {current_price:.6f}\n"
                f"PnL: {pnl_pct:.2f}% on margin\n"
                f"PnL USDT: ${pnl_usdt:.2f}\n"
                f"New Balance: ${new_balance:.2f}\n"
                f"Duration: {int(elapsed)}s"
            )
            return
    
    # Timeout
    try:
        final_price = get_mark_price(symbol)
        if final_price:
            pnl_pct = ((final_price - entry_price) / entry_price) * 100 * LEVERAGE
            if SIDE == "SELL":
                pnl_pct = -pnl_pct
            
            pnl_usdt = current_balance * (pnl_pct / 100)
            new_balance = current_balance + pnl_usdt
            save_balance(new_balance)
            
            notify(
                f"⌛ MOCK TIMEOUT\n"
                f"Symbol: {symbol}\n"
                f"Final Price: {final_price:.6f}\n"
                f"PnL: {pnl_pct:+.2f}% on margin\n"
                f"PnL USDT: ${pnl_usdt:.2f}\n"
                f"New Balance: ${new_balance:.2f}\n"
                f"Duration: {MAX_HOLD_SEC}s"
            )
        else:
            notify(f"⌛ MOCK timeout without exit for {symbol}")
    except Exception as e:
        notify(f"⌛ MOCK timeout for {symbol}: {e}")

# =========================
# Main monitoring loop
# =========================
def main():
    """Main loop to monitor for new Futures listings"""
    scheduler = BackgroundScheduler(timezone=timezone.utc)
    scheduler.start()
    
    notify("🤖 Binance Futures Bot v2 started (API-based)")
    
    current_balance = load_balance()
    notify(f"⚙️ Config: Balance ${current_balance:.2f} @ {LEVERAGE}x, TP: {TAKE_PROFIT_PCT*100:.1f}%, SL: {STOP_LOSS_PCT*100:.1f}%")
    
    # Load known symbols
    known_symbols = load_known_symbols()
    
    if not known_symbols:
        # First run - initialize with current symbols
        print("📝 First run: Initializing known symbols...")
        current_symbols = get_all_futures_symbols()
        known_symbols = set(current_symbols.keys())
        save_known_symbols(known_symbols)
        notify(f"✅ Initialized with {len(known_symbols)} existing Futures symbols")
    else:
        print(f"📝 Loaded {len(known_symbols)} known symbols from state")
    
    notify(f"🔍 Monitoring for new listings every {POLL_SECONDS}s...")
    
    try:
        while True:
            # Detect new listings
            new_symbols = detect_new_listings(known_symbols)
            
            for symbol in new_symbols:
                notify(
                    f"🆕 NEW FUTURES LISTING DETECTED!\n"
                    f"Symbol: {symbol}\n"
                    f"Time (UTC): {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')}"
                )
                
                # Add to known symbols immediately
                known_symbols.add(symbol)
                save_known_symbols(known_symbols)
                
                # Wait a few seconds for the symbol to stabilize
                time.sleep(5)
                
                # Execute mock trade immediately
                try:
                    mock_entry_and_monitor(symbol)
                except Exception as e:
                    notify(f"[TRADE ERR] {symbol}: {e}")
            
            # Sleep until next poll
            time.sleep(POLL_SECONDS)
    
    except KeyboardInterrupt:
        notify("👋 Bot stopped by user")
        scheduler.shutdown(wait=False)
    except Exception as e:
        notify(f"❌ Bot crashed: {e}")
        scheduler.shutdown(wait=False)
        raise

# =========================
# Entry point
# =========================
if __name__ == "__main__":
    main()

