import yfinance as yf
import pandas as pd
import numpy as np
import requests
import json
import os
import time
from datetime import datetime, timezone

# ==========================================
# قناص السوق الأمريكي فقط (<$10) — تجميع، دعم، وبداية حركة
# ==========================================
NTFY_TOPIC = "YOUNES17"
STATE_FILE = "sniper_state.json"

MIN_PRICE = 0.25
MAX_PRICE = 10.00
MAX_TICKERS_PER_RUN = 220

SEED_US_UNDER_10 = [
    "NIO", "LCID", "PLUG", "FCEL", "SNDL", "NOK", "BB", "SNAP",
    "BITF", "CIFR", "HUT", "WULF", "BBAI", "SOUN", "RGTI", "QUBT",
    "SERV", "LUNR", "OPTT", "KULR", "GFAI", "CYN", "BNGO", "SENS",
    "MVIS", "LAZR", "GOEV", "NKLA", "WKHS", "SPCE", "OPEN", "CLOV",
    "MULN", "FFIE", "PSNY", "CHPT", "EVGO", "BLNK", "TLRY", "CGC",
    "ACB", "RIG", "VAL", "KOS", "TELL", "DNN", "UEC", "URG", "UUUU",
    "JOBY", "ACHR", "LILM", "EVTL", "IONQ", "ARQQ", "DPRO", "PDYN",
    "MVST", "QS", "SLDP", "AMPX", "SES", "ABAT", "MP", "LAC", "ALB",
    "SOFI", "RIVN", "MARA", "RIOT", "COIN", "HOOD", "UPST", "AI",
    "AAL", "CCL", "NCLH", "SAVE", "JBLU", "UAL", "LUV", "DAL"
]

def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_state(state):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"Error saving state: {e}")

def send_ntfy(title, message, priority="high", tags="chart_with_upwards_trend"):
    url = f"https://ntfy.sh/{NTFY_TOPIC}"
    headers = {
        "Title": title.encode('utf-8'),
        "Priority": priority,
        "Tags": tags
    }
    try:
        requests.post(url, data=message.encode('utf-8'), headers=headers, timeout=10)
    except Exception as e:
        print(f"Error sending notification: {e}")

def is_us_ticker(sym):
    if not sym or not sym.isalpha():
        return False
    if len(sym) > 5:
        return False
    return True

def fetch_us_under_10_tickers():
    symbols = set(s for s in SEED_US_UNDER_10 if is_us_ticker(s))
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "application/json"
    }

    for offset in [0, 500, 1000]:
        try:
            nasdaq_url = f"https://api.nasdaq.com/api/screener/stocks?tableonly=true&limit=500&offset={offset}"
            res = requests.get(nasdaq_url, headers=headers, timeout=12)
            if res.status_code == 200:
                rows = res.json().get("data", {}).get("table", {}).get("rows", [])
                if not rows:
                    break
                for row in rows:
                    try:
                        sym = row.get("symbol", "").strip().upper()
                        if not is_us_ticker(sym):
                            continue
                        price_str = row.get("lastsale", "").replace("$", "").replace(",", "").strip()
                        vol_str = row.get("volume", "").replace(",", "").strip()
                        price = float(price_str)
                        vol = int(vol_str) if vol_str.isdigit() else 0
                        if MIN_PRICE <= price <= MAX_PRICE and vol >= 20000:
                            symbols.add(sym)
                    except Exception:
                        continue
        except Exception as e:
            print(f"Nasdaq offset {offset} warning: {e}")

    yahoo_urls = [
        "https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved?formatted=false&scrIds=day_gainers&count=150",
        "https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved?formatted=false&scrIds=most_actives&count=150",
        "https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved?formatted=false&scrIds=small_cap_gainers&count=150",
        "https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved?formatted=false&scrIds=undervalued_growth_stocks&count=150"
    ]
    for y_url in yahoo_urls:
        try:
            res = requests.get(y_url, headers=headers, timeout=10)
            if res.status_code == 200:
                quotes = res.json().get("finance", {}).get("result", [{}])[0].get("quotes", [])
                for q in quotes:
                    sym = q.get("symbol", "").strip().upper()
                    region = q.get("region", "US")
                    price = q.get("regularMarketPrice", 0)
                    vol = q.get("regularMarketVolume", 0)
                    if region == "US" and is_us_ticker(sym):
                        if MIN_PRICE <= price <= MAX_PRICE and vol >= 20000:
                            symbols.add(sym)
        except Exception:
            continue

    ticker_list = list(symbols)[:MAX_TICKERS_PER_RUN]
    print(f"US tickers under ${MAX_PRICE} queued: {len(ticker_list)}")
    return ticker_list

def check_monthly_accumulation_and_support(ticker, current_price):
    try:
        daily = ticker.history(period="45d", interval="1d")
        if daily.empty or len(daily) < 15:
            return False, 0.0, "تجميع لحظي على دعم"

        month_bars = daily.iloc[-23:-1] if len(daily) >= 23 else daily.iloc[:-1]
        if len(month_bars) < 10:
            return False, 0.0, "تجميع لحظي على دعم"

        month_high = month_bars['High'].max()
        month_low = month_bars['Low'].min()
        if month_low <= 0:
            return False, 0.0, "تجميع لحظي على دعم"

        month_range_pct = ((month_high - month_low) / month_low) * 100
        support_level = min(month_low, month_bars['Low'].iloc[-10:].min())
        near_support = (current_price >= support_level * 0.98) and (current_price <= support_level * 1.10)

        if month_range_pct <= 50.0 and near_support:
            return True, support_level, f"تجميع شهري على دعم (${support_level:.2f})"
        elif near_support:
            return True, support_level, f"ارتكاز على دعم (${support_level:.2f})"
    except Exception:
        pass
    return False, 0.0, "تجميع لحظي على دعم"

def calculate_indicators(df):
    df['EMA9'] = df['Close'].ewm(span=9, adjust=False).mean()
    df['EMA21'] = df['Close'].ewm(span=21, adjust=False).mean()
    df['Vol_SMA20'] = df['Volume'].rolling(window=20).mean()

    df['BB_Mid'] = df['Close'].rolling(window=20).mean()
    df['BB_Std'] = df['Close'].rolling(window=20).std()
    df['BB_Upper'] = df['BB_Mid'] + (2 * df['BB_Std'])
    df['BB_Lower'] = df['BB_Mid'] - (2 * df['BB_Std'])
    df['BB_Width'] = (df['BB_Upper'] - df['BB_Lower']) / df['BB_Mid']

    high_low = df['High'] - df['Low']
    high_close = np.abs(df['High'] - df['Close'].shift())
    low_close = np.abs(df['Low'] - df['Close'].shift())
    ranges = pd.concat([high_low, high_close, low_close], axis=1)
    true_range = np.max(ranges, axis=1)
    df['ATR'] = true_range.rolling(14).mean()

    delta = df['Close'].diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
    rs = gain / loss
    df['RSI'] = 100 - (100 / (1 + rs))
    return df

def analyze_stock(symbol, state):
    try:
        ticker = yf.Ticker(symbol)
        df = ticker.history(period="5d", interval="5m", prepost=True)
        if df.empty or len(df) < 25:
            return

        curr = df.iloc[-1]
        if not (MIN_PRICE <= curr['Close'] <= MAX_PRICE):
            return

        df = calculate_indicators(df)
        curr = df.iloc[-1]
        prev1 = df.iloc[-2]

        if pd.isna(curr['Vol_SMA20']) or curr['Vol_SMA20'] == 0 or pd.isna(curr['ATR']):
            return

        rvol_curr = curr['Volume'] / curr['Vol_SMA20']
        rvol_prev1 = prev1['Volume'] / curr['Vol_SMA20']
        pct_curr = ((curr['Close'] - curr['Open']) / curr['Open']) * 100

        local_support = df['Low'].iloc[-13:-1].min()
        near_local_support = (curr['Low'] <= local_support * 1.03) and (curr['Close'] > curr['Open'])

        quiet_window = df.iloc[-9:-1]
        quiet_ranges_pct = ((quiet_window['High'] - quiet_window['Low']) / quiet_window['Low']) * 100
        avg_quiet_range = quiet_ranges_pct.mean()
        avg_quiet_vol = quiet_window['Volume'].mean()

        curr_range_pct = ((curr['High'] - curr['Low']) / curr['Low']) * 100
        candle_range = curr['High'] - curr['Low']
        body = abs(curr['Close'] - curr['Open'])

        is_clear_bull_candle = (
            curr['Close'] > curr['Open'] and
            candle_range > 0 and
            (body / candle_range) >= 0.45 and
            pct_curr >= 0.50
        )

        has_month_acc, month_sup, acc_label = check_monthly_accumulation_and_support(ticker, curr['Close'])

        is_acc_move_start = (
            is_clear_bull_candle and
            curr['Volume'] >= 5000 and
            (
                has_month_acc or
                (near_local_support and rvol_curr >= 1.15) or
                (avg_quiet_range <= 1.0 and curr_range_pct >= avg_quiet_range * 1.7 and avg_quiet_vol > 0 and curr['Volume'] >= avg_quiet_vol * 1.8)
            )
        )

        recent_high = df['High'].iloc[-13:-1].max()
        avg_bb_width = df['BB_Width'].iloc[-20:-1].mean()

        sym_state = state.get(symbol, {"stage": 0, "stage1_high": 0.0, "last_alert_ts": ""})
        current_bar_ts = str(df.index[-1])

        if sym_state.get("last_alert_ts") == current_bar_ts:
            return

        lower_wick = min(curr['Open'], curr['Close']) - curr['Low']
        is_absorption = (lower_wick > body * 2.5) and (rvol_curr >= 2.0) and (curr['Close'] >= curr['Open'])

        if (rvol_curr >= 4.5 and curr['Close'] > curr['Open']) or (pct_curr >= 3.2) or is_absorption:
            reason = []
            if rvol_curr >= 4.5:
                reason.append(f"فوليوم شاذ ({rvol_curr:.1f}x)")
            if pct_curr >= 3.2:
                reason.append(f"قفزة سعرية مفاجئة (+{pct_curr:.2f}%)")
            if is_absorption:
                reason.append("ذيل امتصاص وشراء مخفي من القاع")

            title = f"👁️ حركة غريبة (US <$10): {symbol} (${curr['Close']:.2f})"
            msg = (
                f"نشاط غير طبيعي على سهم أمريكي تحت 10$:\n"
                f"• السبب: {' + '.join(reason)}\n"
                f"• السعر الحالي: ${curr['Close']:.2f}\n"
                f"• السيولة النسبية: {rvol_curr:.1f}x\n"
                f"• تغير الشمعة: {pct_curr:+.2f}%"
            )
            send_ntfy(title, msg, priority="urgent", tags="eyes,zap")
            sym_state["last_alert_ts"] = current_bar_ts
            state[symbol] = sym_state
            return

        is_breakout = (
            curr['Close'] > recent_high and
            curr['Close'] > curr['Open'] and
            rvol_curr >= 2.0 and
            (pct_curr >= 1.0 or sym_state.get("stage", 0) >= 1)
        )

        if is_breakout and sym_state.get("stage", 0) < 3:
            entry = curr['Close']
            atr = curr['ATR']
            t1 = round(entry + (atr * 1.5), 2)
            t2 = round(entry + (atr * 3.0), 2)
            t3 = round(entry + (atr * 5.0), 2)
            sl = round(min(curr['Low'], prev1['Low']) - (atr * 0.3), 2)

            title = f"🚀 [3/3] انفجار السهم والأهداف: {symbol} (${entry:.2f})"
            msg = (
                f"تأكيد انفجار سهم أمريكي تحت 10$ واختراق المقاومة!\n"
                f"• سعر الانطلاق: ${entry:.2f} (+{pct_curr:.2f}%)\n"
                f"• السيولة (RVOL): {rvol_curr:.1f}x\n"
                f"🎯 الهدف الأول: ${t1}\n"
                f"🎯 الهدف الثاني: ${t2}\n"
                f"🎯 الهدف الثالث: ${t3}\n"
                f"🛑 وقف الخسارة: ${sl}"
            )
            send_ntfy(title, msg, priority="urgent", tags="rocket,dart")
            state[symbol] = {"stage": 3, "stage1_high": curr['High'], "last_alert_ts": current_bar_ts}
            return

        stage1_high = sym_state.get("stage1_high", prev1['High'])
        is_stage2 = (
            (sym_state.get("stage") == 1 or (prev1['Close'] > prev1['Open'] and rvol_prev1 >= 1.2)) and
            curr['Close'] > stage1_high and
            curr['Close'] > curr['Open'] and
            rvol_curr >= 1.4 and
            curr['Close'] >= curr['EMA21']
        )

        if is_stage2 and sym_state.get("stage", 0) < 2:
            title = f"⚡ [2/3] اختراق الشمعة الثانية: {symbol} (${curr['Close']:.2f})"
            msg = (
                f"الشمعة الثانية تجاوزت قمة الأولى بسيولة متزايدة!\n"
                f"• السعر الحالي: ${curr['Close']:.2f} (تجاوز ${stage1_high:.2f})\n"
                f"• السيولة النسبية: {rvol_curr:.1f}x\n"
                f"• مقاومة الانفجار القادمة: ${recent_high:.2f}"
            )
            send_ntfy(title, msg, priority="high", tags="zap,chart_with_upwards_trend")
            state[symbol] = {"stage": 2, "stage1_high": curr['High'], "last_alert_ts": current_bar_ts}
            return

        is_squeezed = curr['BB_Width'] <= (avg_bb_width * 1.25)
        is_stage1 = (
            is_acc_move_start or (
                is_clear_bull_candle and
                0.50 <= pct_curr < 2.5 and
                rvol_curr >= 1.25 and
                curr['Close'] >= curr['EMA9'] and
                45 <= curr['RSI'] <= 76 and
                (is_squeezed or curr['EMA9'] >= curr['EMA21'])
            )
        )

        if is_stage1 and sym_state.get("stage", 0) == 0:
            sup_text = acc_label if has_month_acc else f"دعم لحظي (${local_support:.2f})"
            title = f"🟢 [1/3] بداية حركة من دعم/تجميع: {symbol} (${curr['Close']:.2f})"
            msg = (
                f"رصد بداية حركة صاعدة من منطقة دعم/تجميع (<$10):\n"
                f"• الوضع: {sup_text}\n"
                f"• السعر الحالي: ${curr['Close']:.2f} (+{pct_curr:.2f}%)\n"
                f"• السيولة النسبية: {rvol_curr:.1f}x\n"
                f"• نقطة التأكيد القادمة (قمة الشمعة): ${curr['High']:.2f}"
            )
            send_ntfy(title, msg, priority="high", tags="green_circle,chart_with_upwards_trend")
            state[symbol] = {"stage": 1, "stage1_high": curr['High'], "last_alert_ts": current_bar_ts}
            return

        if curr['Close'] < curr['EMA21'] and sym_state.get("stage", 0) > 0:
            state[symbol] = {"stage": 0, "stage1_high": 0.0, "last_alert_ts": current_bar_ts}

    except Exception as e:
        print(f"Error analyzing {symbol}: {e}")

def main():
    print(f"Running US-Only Under-$10 Sniper at {datetime.now(timezone.utc)} UTC...")
    state = load_state()
    tickers = fetch_us_under_10_tickers()
    for sym in tickers:
        analyze_stock(sym, state)
        time.sleep(0.15)
    save_state(state)
    print("Scan completed.")

if __name__ == "__main__":
    main()
