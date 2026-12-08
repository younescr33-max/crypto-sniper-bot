import yfinance as yf
import pandas as pd
import numpy as np
import requests
import json
import os
import time
from datetime import datetime, timezone

NTFY_TOPIC = 'YOUNES17'
STATE_FILE = 'sniper_state.json'
MIN_PRICE = 0.25
MAX_PRICE = 10.00
MAX_TICKERS_PER_RUN = 65
SEND_TEST_ON_DISPATCH = os.getenv('GITHUB_EVENT_NAME') == 'workflow_dispatch' or os.getenv('TEST_ALERT') == '1'

SEED_US_UNDER_10 = [
    'NIO', 'LCID', 'PLUG', 'FCEL', 'SNDL', 'NOK', 'BB', 'SNAP',
    'BITF', 'CIFR', 'HUT', 'WULF', 'BBAI', 'SOUN', 'RGTI', 'QUBT',
    'SERV', 'LUNR', 'OPTT', 'KULR', 'GFAI', 'CYN', 'BNGO', 'SENS',
    'MVIS', 'LAZR', 'GOEV', 'NKLA', 'WKHS', 'SPCE', 'OPEN', 'CLOV',
    'TLRY', 'CGC', 'ACB', 'RIG', 'VAL', 'KOS', 'TELL', 'DNN', 'UEC',
    'JOBY', 'ACHR', 'IONQ', 'ARQQ', 'DPRO', 'PDYN', 'MVST', 'QS',
    'SOFI', 'RIVN', 'MARA', 'RIOT', 'HOOD', 'UPST', 'AI', 'AAL', 'CCL', 'JBLU'
]

def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_state(state):
    try:
        with open(STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print('Error saving state:', e)

def send_ntfy(title, message, priority='high', tags='chart_with_upwards_trend'):
    url = f'https://ntfy.sh/{NTFY_TOPIC}'
    headers = {
        'Title': title.encode('utf-8'),
        'Priority': priority,
        'Tags': tags
    }
    try:
        r = requests.post(url, data=message.encode('utf-8'), headers=headers, timeout=10)
        print('ntfy status:', r.status_code, title)
    except Exception as e:
        print('Error sending notification:', e)

def is_us_ticker(sym):
    return bool(sym and sym.isalpha() and len(sym) <= 5)

def fetch_us_under_10_tickers():
    symbols = set(s for s in SEED_US_UNDER_10 if is_us_ticker(s))
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept': 'application/json'
    }
    try:
        nasdaq_url = 'https://api.nasdaq.com/api/screener/stocks?tableonly=true&limit=250&offset=0'
        res = requests.get(nasdaq_url, headers=headers, timeout=8)
        if res.status_code == 200:
            rows = res.json().get('data', {}).get('table', {}).get('rows', [])
            for row in rows:
                try:
                    sym = row.get('symbol', '').strip().upper()
                    if not is_us_ticker(sym):
                        continue
                    price_str = row.get('lastsale', '').replace('$', '').replace(',', '').strip()
                    vol_str = row.get('volume', '').replace(',', '').strip()
                    price = float(price_str)
                    vol = int(vol_str) if vol_str.isdigit() else 0
                    if MIN_PRICE <= price <= MAX_PRICE and vol >= 30000:
                        symbols.add(sym)
                except Exception:
                    continue
    except Exception as e:
        print('Nasdaq fetch note:', e)

    yahoo_urls = [
        'https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved?formatted=false&scrIds=day_gainers&count=80',
        'https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved?formatted=false&scrIds=most_actives&count=80'
    ]
    for y_url in yahoo_urls:
        try:
            res = requests.get(y_url, headers=headers, timeout=8)
            if res.status_code == 200:
                quotes = res.json().get('finance', {}).get('result', [{}])[0].get('quotes', [])
                for q in quotes:
                    sym = q.get('symbol', '').strip().upper()
                    region = q.get('region', 'US')
                    price = q.get('regularMarketPrice', 0)
                    vol = q.get('regularMarketVolume', 0)
                    if region == 'US' and is_us_ticker(sym) and (MIN_PRICE <= price <= MAX_PRICE) and vol >= 30000:
                        symbols.add(sym)
        except Exception:
            continue

    selected = list(symbols)[:MAX_TICKERS_PER_RUN]
    print('Tickers queued:', len(selected))
    return selected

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

def check_daily_support_and_acc(symbol, current_price):
    try:
        daily = yf.download(symbol, period='40d', interval='1d', progress=False, threads=False)
        if daily is None or daily.empty:
            return False, 0.0, 'دعم لحظي'
        if isinstance(daily.columns, pd.MultiIndex):
            daily.columns = daily.columns.get_level_values(0)
        if len(daily) < 12:
            return False, 0.0, 'دعم لحظي'
        month_bars = daily.iloc[-23:-1] if len(daily) >= 23 else daily.iloc[:-1]
        if len(month_bars) < 8:
            return False, 0.0, 'دعم لحظي'
        m_high = float(month_bars['High'].max())
        m_low = float(month_bars['Low'].min())
        if m_low <= 0:
            return False, 0.0, 'دعم لحظي'
        range_pct = ((m_high - m_low) / m_low) * 100
        sup = min(m_low, float(month_bars['Low'].iloc[-8:].min()))
        near_sup = (current_price >= sup * 0.98) and (current_price <= sup * 1.12)
        if range_pct <= 55.0 and near_sup:
            return True, sup, f'تجميع شهري على دعم (${sup:.2f})'
        if near_sup:
            return True, sup, f'ارتكاز على دعم (${sup:.2f})'
    except Exception:
        pass
    return False, 0.0, 'دعم لحظي'

def analyze_stock(symbol, state):
    try:
        df = yf.download(symbol, period='5d', interval='5m', prepost=True, progress=False, threads=False)
        if df is None or df.empty:
            return
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        if len(df) < 25:
            return
        curr = df.iloc[-1]
        close_val = float(curr['Close'])
        open_val = float(curr['Open'])
        high_val = float(curr['High'])
        low_val = float(curr['Low'])
        vol_val = float(curr['Volume'])
        if not (MIN_PRICE <= close_val <= MAX_PRICE) or open_val <= 0:
            return
        df = calculate_indicators(df)
        curr = df.iloc[-1]
        prev1 = df.iloc[-2]
        vol_sma = float(curr['Vol_SMA20']) if pd.notna(curr['Vol_SMA20']) else 0.0
        atr_val = float(curr['ATR']) if pd.notna(curr['ATR']) else 0.0
        if vol_sma <= 0 or atr_val <= 0:
            return
        rvol_curr = vol_val / vol_sma
        rvol_prev1 = float(prev1['Volume']) / vol_sma
        pct_curr = ((close_val - open_val) / open_val) * 100
        local_support = float(df['Low'].iloc[-13:-1].min())
        near_local_support = (low_val <= local_support * 1.03) and (close_val > open_val)
        quiet_window = df.iloc[-9:-1]
        avg_quiet_range = (((quiet_window['High'] - quiet_window['Low']) / quiet_window['Low']) * 100).mean()
        avg_quiet_vol = float(quiet_window['Volume'].mean())
        curr_range_pct = ((high_val - low_val) / low_val) * 100 if low_val > 0 else 0.0
        candle_range = high_val - low_val
        body = abs(close_val - open_val)
        is_clear_bull = (close_val > open_val) and (candle_range > 0) and ((body / candle_range) >= 0.45) and (pct_curr >= 0.5)
        sym_state = state.get(symbol, {'stage': 0, 'stage1_high': 0.0, 'last_alert_ts': ''})
        current_bar_ts = str(df.index[-1])
        if sym_state.get('last_alert_ts') == current_bar_ts:
            return
        lower_wick = min(open_val, close_val) - low_val
        is_absorption = (lower_wick > body * 2.5) and (rvol_curr >= 2.0) and (close_val >= open_val)
        if (rvol_curr >= 4.5 and close_val > open_val) or (pct_curr >= 3.2) or is_absorption:
            reasons = []
            if rvol_curr >= 4.5:
                reasons.append(f'فوليوم شاذ ({rvol_curr:.1f}x)')
            if pct_curr >= 3.2:
                reasons.append(f'قفزة سعرية مفاجئة (+{pct_curr:.2f}%)')
            if is_absorption:
                reasons.append('ذيل امتصاص وشراء مخفي من القاع')
            title = f'حركة غريبة (US <$10): {symbol} (${close_val:.2f})'
            msg = (
                f'نشاط غير طبيعي على سهم أمريكي تحت 10$:\n'
                f'• السبب: ' + ' + '.join(reasons) + '\n'
                f'• السعر: ${close_val:.2f} | السيولة: {rvol_curr:.1f}x\n'
                f'• تغير الشمعة: {pct_curr:+.2f}%'
            )
            send_ntfy(title, msg, priority='urgent', tags='eyes,zap')
            sym_state['last_alert_ts'] = current_bar_ts
            state[symbol] = sym_state
            return
        recent_high = float(df['High'].iloc[-13:-1].max())
        ema9 = float(curr['EMA9'])
        ema21 = float(curr['EMA21'])
        rsi_val = float(curr['RSI']) if pd.notna(curr['RSI']) else 50.0
        bb_w = float(curr['BB_Width']) if pd.notna(curr['BB_Width']) else 0.0
        avg_bb_w = float(df['BB_Width'].iloc[-20:-1].mean()) if len(df) >= 21 else bb_w
        is_breakout = (
            close_val > recent_high and
            close_val > open_val and
            rvol_curr >= 2.0 and
            (pct_curr >= 1.0 or sym_state.get('stage', 0) >= 1)
        )
        if is_breakout and sym_state.get('stage', 0) < 3:
            t1 = round(close_val + (atr_val * 1.5), 2)
            t2 = round(close_val + (atr_val * 3.0), 2)
            t3 = round(close_val + (atr_val * 5.0), 2)
            sl = round(min(low_val, float(prev1['Low'])) - (atr_val * 0.3), 2)
            title = f'[3/3] انفجار السهم والأهداف: {symbol} (${close_val:.2f})'
            msg = (
                f'تأكيد انفجار سهم أمريكي تحت 10$ واختراق المقاومة!\n'
                f'• سعر الانطلاق: ${close_val:.2f} (+{pct_curr:.2f}%) | السيولة: {rvol_curr:.1f}x\n'
                f'• الهدف 1: ${t1} | الهدف 2: ${t2} | الهدف 3: ${t3}\n'
                f'• وقف الخسارة: ${sl}'
            )
            send_ntfy(title, msg, priority='urgent', tags='rocket,dart')
            state[symbol] = {'stage': 3, 'stage1_high': high_val, 'last_alert_ts': current_bar_ts}
            return
        stage1_high = float(sym_state.get('stage1_high', float(prev1['High'])))
        is_stage2 = (
            (sym_state.get('stage') == 1 or (float(prev1['Close']) > float(prev1['Open']) and rvol_prev1 >= 1.2)) and
            close_val > stage1_high and
            close_val > open_val and
            rvol_curr >= 1.4 and
            close_val >= ema21
        )
        if is_stage2 and sym_state.get('stage', 0) < 2:
            title = f'[2/3] اختراق الشمعة الثانية: {symbol} (${close_val:.2f})'
            msg = (
                f'الشمعة الثانية تجاوزت قمة الأولى بسيولة متزايدة!\n'
                f'• السعر: ${close_val:.2f} (تجاوز ${stage1_high:.2f}) | السيولة: {rvol_curr:.1f}x\n'
                f'• مقاومة الانفجار القادمة: ${recent_high:.2f}'
            )
            send_ntfy(title, msg, priority='high', tags='zap,chart_with_upwards_trend')
            state[symbol] = {'stage': 2, 'stage1_high': high_val, 'last_alert_ts': current_bar_ts}
            return
        has_m_acc, _, acc_label = check_daily_support_and_acc(symbol, close_val)
        is_acc_start = (
            is_clear_bull and
            vol_val >= 5000 and
            (
                has_m_acc or
                (near_local_support and rvol_curr >= 1.15) or
                (avg_quiet_range <= 1.0 and curr_range_pct >= avg_quiet_range * 1.7 and avg_quiet_vol > 0 and vol_val >= avg_quiet_vol * 1.8)
            )
        )
        is_squeezed = (avg_bb_w > 0) and (bb_w <= avg_bb_w * 1.25)
        is_stage1 = (
            is_acc_start or (
                is_clear_bull and
                0.5 <= pct_curr < 2.5 and
                rvol_curr >= 1.25 and
                close_val >= ema9 and
                45 <= rsi_val <= 76 and
                (is_squeezed or ema9 >= ema21)
            )
        )
        if is_stage1 and sym_state.get('stage', 0) == 0:
            sup_text = acc_label if has_m_acc else f'دعم لحظي (${local_support:.2f})'
            title = f'[1/3] بداية حركة من دعم/تجميع: {symbol} (${close_val:.2f})'
            msg = (
                f'رصد بداية حركة صاعدة من منطقة دعم/تجميع (<$10):\n'
                f'• الوضع: ' + sup_text + '\n'
                f'• السعر: ${close_val:.2f} (+{pct_curr:.2f}%) | السيولة: {rvol_curr:.1f}x\n'
                f'• نقطة التأكيد القادمة: ${high_val:.2f}'
            )
            send_ntfy(title, msg, priority='high', tags='green_circle,chart_with_upwards_trend')
            state[symbol] = {'stage': 1, 'stage1_high': high_val, 'last_alert_ts': current_bar_ts}
            return
        if close_val < ema21 and sym_state.get('stage', 0) > 0:
            state[symbol] = {'stage': 0, 'stage1_high': 0.0, 'last_alert_ts': current_bar_ts}
    except Exception as e:
        print('Error analyzing', symbol, e)

def main():
    start_time = time.time()
    print('Running Fast US Under-$10 Sniper at', datetime.now(timezone.utc), 'UTC')
    if SEND_TEST_ON_DISPATCH:
        send_ntfy(
            'اختبار قناة YOUNES17',
            'تم تشغيل قناص السوق الأمريكي (<$10) بنجاح، والربط مع قناة YOUNES17 يعمل.',
            priority='default',
            tags='white_check_mark'
        )
    state = load_state()
    tickers = fetch_us_under_10_tickers()
    for sym in tickers:
        if time.time() - start_time > 140:
            print('Time guard triggered, finishing scan cleanly.')
            break
        analyze_stock(sym, state)
    save_state(state)
    print('Scan completed in', round(time.time() - start_time, 1), 's')

if __name__ == '__main__':
    main()
