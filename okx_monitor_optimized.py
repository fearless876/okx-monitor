import time
import requests
import json
import base64
import hmac
import hashlib
from datetime import datetime, timezone, timedelta
import os
import pandas as pd
import numpy as np

# 从环境变量获取敏感信息
API_KEY = os.getenv("OKX_API_KEY", "07ac3d9c-34d7-4ccf-9b83-2d1d40c0d95e")
SECRET_KEY = os.getenv("OKX_SECRET_KEY", "DBA847402734BAF4B104C63F897C1DDC")
PASSPHRASE = os.getenv("OKX_PASSPHRASE", "FungChun3549168**")
WECOM_WEBHOOK = os.getenv("WECOM_WEBHOOK", "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=b45a3afd-73b0-4135-8e94-845323421b6a")

# OKX API 端点
BASE_URL = "https://www.okx.com"

# 监控配置
SYMBOLS = ["BTC-USDT-SWAP", "ETH-USDT-SWAP", "XRP-USDT-SWAP", 
           "ADA-USDT-SWAP", "SOL-USDT-SWAP", "DOGE-USDT-SWAP"]
TIMEFRAMES = ["15m", "1H", "4H", "12H", "1D"]
SCAN_INTERVAL = 900  # 15分钟扫描间隔(秒)

# 用于记录已推送的信号,避免重复(key: symbol_timeframe_signal_time)
sent_signals = {}

# OKX API 签名生成
def generate_signature(timestamp, method, request_path, body=""):
    message = f"{timestamp}{method}{request_path}{body}"
    mac = hmac.new(SECRET_KEY.encode(), message.encode(), hashlib.sha256)
    return base64.b64encode(mac.digest()).decode()

def get_timestamp():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace("+00:00", "Z")

def send_okx_request(method, endpoint, body=None):
    url = BASE_URL + endpoint
    timestamp = get_timestamp()
    headers = {
        "OK-ACCESS-KEY": API_KEY,
        "OK-ACCESS-SIGN": generate_signature(timestamp, method, endpoint, json.dumps(body) if body else ""),
        "OK-ACCESS-TIMESTAMP": timestamp,
        "OK-ACCESS-PASSPHRASE": PASSPHRASE,
        "Content-Type": "application/json"
    }
    
    response = requests.request(method, url, headers=headers, json=body)
    return response.json()

# 获取K线数据
def get_klines(symbol, timeframe, limit=100):
    """获取K线数据用于技术分析"""
    endpoint = f"/api/v5/market/candles?instId={symbol}&bar={timeframe}&limit={limit}"
    return send_okx_request("GET", endpoint)

# 技术指标计算
def calculate_macd(prices, fast=12, slow=26, signal=9):
    """计算MACD指标"""
    df = pd.DataFrame(prices, columns=['close'])
    df['ema_fast'] = df['close'].ewm(span=fast).mean()
    df['ema_slow'] = df['close'].ewm(span=slow).mean()
    df['macd'] = df['ema_fast'] - df['ema_slow']
    df['signal'] = df['macd'].ewm(span=signal).mean()
    df['histogram'] = df['macd'] - df['signal']
    return df[['macd', 'signal', 'histogram']].iloc[-3:].values

def calculate_rsi(prices, period=14):
    """计算RSI指标"""
    df = pd.DataFrame(prices, columns=['close'])
    delta = df['close'].diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss
    rsi = 100 - (100 / (1 + rs))
    return rsi.iloc[-3:].values

def detect_candlestick_pattern(candles):
    """检测K线形态"""
    if len(candles) < 5:
        return None, None
    
    latest = candles[-1]
    prev1 = candles[-2]
    prev2 = candles[-3]
    prev3 = candles[-4]
    prev4 = candles[-5]
    
    # 当前K线数据
    o = float(latest[1])
    h = float(latest[2])
    l = float(latest[3])
    c = float(latest[4])
    
    # 前一根K线
    o1 = float(prev1[1])
    h1 = float(prev1[2])
    l1 = float(prev1[3])
    c1 = float(prev1[4])
    
    # 前两根K线
    o2 = float(prev2[1])
    h2 = float(prev2[2])
    l2 = float(prev2[3])
    c2 = float(prev2[4])
    
    # 前三根K线
    o3 = float(prev3[1])
    c3 = float(prev3[4])
    
    # 前四根K线
    o4 = float(prev4[1])
    c4 = float(prev4[4])
    
    body = abs(c - o)
    range_p = h - l
    upper_shadow = h - max(o, c)
    lower_shadow = min(o, c) - l
    
    body1 = abs(c1 - o1)
    range1 = h1 - l1
    
    body2 = abs(c2 - o2)
    
    # 判断是否在底部或顶部(简化判断：看前几根K线的位置)
    avg_price = (c + c1 + c2 + c3 + c4) / 5
    is_bottom = c < avg_price * 0.98
    is_top = c > avg_price * 1.02
    
    # === 单根K线形态 ===
    
    # 锤子线/吊颈线(下影线长，上影线短，实体小)
    if range_p > 0 and lower_shadow > body * 2 and upper_shadow < body * 0.3:
        if is_bottom:
            return "底部锤子线", "buy"
        elif is_top:
            return "高位吊颈线", "sell"
    
    # 流星线/倒锤子线(上影线长，下影线短，实体小)
    if range_p > 0 and upper_shadow > body * 2 and lower_shadow < body * 0.3:
        if is_top:
            return "高位流星线", "sell"
        elif is_bottom and body > 0:
            return "底部倒锤子线", "buy"
    
    # 蜻蜓十字星(看涨)
    if range_p > 0 and body / range_p < 0.1 and upper_shadow / range_p < 0.1:
        return "蜻蜓十字星", "buy"
    
    # 墓碑十字星(看跌)
    if range_p > 0 and body / range_p < 0.1 and lower_shadow / range_p < 0.1:
        return "墓碑十字星", "sell"
    
    # === 两根K线形态 ===
    
    # 看涨吞没(当前大阳线完全覆盖前一根阴线)
    if (c1 < o1 and c > o and 
        c > o1 and o < c1 and 
        body > body1 * 1.2 and is_bottom):
        return "看涨吞没", "buy"
    
    # 看跌吞没(当前大阴线完全覆盖前一根阳线)
    if (c1 > o1 and c < o and 
        c < o1 and o > c1 and 
        body > body1 * 1.2 and is_top):
        return "看跌吞没", "sell"
    
    # 曙光初现(底部：前一根大阴线+当前阳线收在前K线实体一半以上)
    if (c1 < o1 and c > o and 
        c > (o1 + c1) / 2 and c < o1 and 
        is_bottom):
        return "曙光初现", "buy"
    
    # 乌云盖顶(顶部：前一根大阳线+当前阴线收在前K线实体一半以下)
    if (c1 > o1 and c < o and 
        c < (o1 + c1) / 2 and c > c1 and 
        is_top):
        return "乌云盖顶", "sell"
    
    # === 三根K线形态 ===
    
    # 早晨之星/启明星(看涨三星)
    if (c2 < o2 and  # 第一根阴线
        abs(c1 - o1) < body2 * 0.3 and  # 第二根小实体
        c > o and c > (o2 + c2) / 2 and  # 第三根阳线收在第一根实体中部以上
        is_bottom):
        return "早晨之星", "buy"
    
    # 黄昏之星(看跌三星)
    if (c2 > o2 and  # 第一根阳线
        abs(c1 - o1) < body2 * 0.3 and  # 第二根小实体
        c < o and c < (o2 + c2) / 2 and  # 第三根阴线收在第一根实体中部以下
        is_top):
        return "黄昏之星", "sell"
    
    # 红三兵(连续三根上涨阳线，每根收盘价和最低价都高于前一根)
    if (c2 > o2 and c1 > o1 and c > o and
        c1 > c2 and c > c1 and
        l1 > l2 and l > l1 and
        body > 0 and body1 > 0 and body2 > 0):
        return "红三兵", "buy"
    
    # 三只乌鸦(连续三根下跌阴线，每根收盘价和最高价都低于前一根)
    if (c2 < o2 and c1 < o1 and c < o and
        c1 < c2 and c < c1 and
        h1 < h2 and h < h1 and
        body > 0 and body1 > 0 and body2 > 0):
        return "三只乌鸦", "sell"
    
    return None, None

# 信号检测
def analyze_signals(symbol, timeframe):
    """分析并检测交易信号"""
    result = get_klines(symbol, timeframe, 100)
    
    if result.get('code') != '0':
        print(f"获取K线数据失败: {symbol} {timeframe}")
        return None
    
    candles = result['data']
    if len(candles) < 30:
        return None
    
    # 准备价格数据
    closes = [float(c[4]) for c in reversed(candles)]
    
    # 计算技术指标
    macd_data = calculate_macd(closes)
    rsi_data = calculate_rsi(closes)
    pattern, pattern_direction = detect_candlestick_pattern(list(reversed(candles)))
    
    # 获取最新数据
    current_macd = macd_data[-1][0]
    current_signal = macd_data[-1][1]
    current_histogram = macd_data[-1][2]
    prev_histogram = macd_data[-2][2]
    current_rsi = rsi_data[-1]
    prev_rsi = rsi_data[-2]
    
    current_price = float(candles[0][4])
    
    signals = []
    
    # MACD信号检测
    macd_signal = None
    if prev_histogram < 0 and current_histogram > 0 and current_macd < 0:
        macd_signal = {
            "type": "buy",
            "desc": "在零轴下方形成金叉,绿色动能柱开始放量"
        }
    elif prev_histogram > 0 and current_histogram < 0 and current_macd > 0:
        macd_signal = {
            "type": "sell",
            "desc": "在零轴上方形成死叉,红色动能柱增长"
        }
    
    # RSI信号检测
    rsi_signal = None
    if prev_rsi <= 30 and current_rsi > 30 and current_rsi < 50:
        rsi_signal = {
            "type": "buy",
            "desc": f"自超卖区(≤30)反弹至{current_rsi:.0f}"
        }
    elif prev_rsi >= 70 and current_rsi < 70:
        rsi_signal = {
            "type": "sell",
            "desc": f"形成顶背离后下穿70超买线"
        }
    
    # K线形态信号
    pattern_signal = None
    if pattern:
        pattern_signal = {
            "type": pattern_direction,
            "desc": pattern
        }
    
    # 判断是否有至少两个相同方向的信号
    buy_signals = [s for s in [macd_signal, rsi_signal, pattern_signal] if s and s['type'] == 'buy']
    sell_signals = [s for s in [macd_signal, rsi_signal, pattern_signal] if s and s['type'] == 'sell']
    
    if len(buy_signals) >= 2:
        return {
            "direction": "buy",
            "symbol": symbol,
            "timeframe": timeframe,
            "price": current_price,
            "pattern": pattern_signal['desc'] if pattern_signal else "无明显形态",
            "macd": macd_signal['desc'] if macd_signal else None,
            "rsi": rsi_signal['desc'] if rsi_signal else None,
            "current_rsi": current_rsi
        }
    elif len(sell_signals) >= 2:
        return {
            "direction": "sell",
            "symbol": symbol,
            "timeframe": timeframe,
            "price": current_price,
            "pattern": pattern_signal['desc'] if pattern_signal else "无明显形态",
            "macd": macd_signal['desc'] if macd_signal else None,
            "rsi": rsi_signal['desc'] if rsi_signal else None,
            "current_rsi": current_rsi
        }
    
    return None

# 企业微信推送
def send_wecom_notification(signal_data):
    """发送企业微信通知"""
    direction_emoji = "📈" if signal_data['direction'] == 'buy' else "📉"
    direction_text = "买入信号" if signal_data['direction'] == 'buy' else "卖出信号"
    
    # 时间框架映射
    timeframe_map = {
        "15m": "15分钟图",
        "1H": "1小时图",
        "4H": "4小时图",
        "12H": "12小时图",
        "1D": "日线图"
    }
    
    # 计算建议价格
    price = signal_data['price']
    if signal_data['direction'] == 'buy':
        stop_loss = price * 0.988
        target = price * 1.023
        leverage = "≤20x"
    else:
        stop_loss = price * 1.012
        target = price * 0.978
        leverage = "≤15x"
    
    # 构建技术指标描述
    indicators = []
    if signal_data['macd']:
        indicators.append(f"    • MACD:{signal_data['macd']}")
    if signal_data['rsi']:
        indicators.append(f"    • RSI:{signal_data['rsi']}")
    
    indicators_text = "\n".join(indicators)
    
    symbol_display = signal_data['symbol'].replace("-SWAP", " 永续合约")
    
    content = f"""【{direction_emoji} 合约{direction_text}】
⏰ 信号时间:{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} (UTC+8)
💰 交易标的:{symbol_display}
⏳ 时间框架:{timeframe_map.get(signal_data['timeframe'], signal_data['timeframe'])}
📊 K线形态:{signal_data['pattern']}
🔧 技术指标:
{indicators_text}
🎯 操作建议:考虑轻仓开{'多' if signal_data['direction'] == 'buy' else '空'}
⚠️ 关键位置:
    • 开仓位:${price:,.2f} 附近
    • 杠杆:{leverage}
    • 止损位:${stop_loss:,.2f}
    • 目标位:${target:,.2f}"""

    payload = {
        "msgtype": "text",
        "text": {
            "content": content
        }
    }
    
    try:
        response = requests.post(WECOM_WEBHOOK, json=payload)
        if response.json().get('errcode') == 0:
            print(f"✅ 推送成功: {signal_data['symbol']} {signal_data['timeframe']} {direction_text}")
            return True
        else:
            print(f"❌ 推送失败: {response.json()}")
            return False
    except Exception as e:
        print(f"❌ 推送异常: {e}")
        return False

# 检查是否已推送
def is_signal_sent(symbol, timeframe, direction):
    """检查信号是否在15分钟内已推送"""
    key = f"{symbol}_{timeframe}_{direction}"
    current_time = datetime.now()
    
    if key in sent_signals:
        last_sent = sent_signals[key]
        if (current_time - last_sent).total_seconds() < SCAN_INTERVAL:
            return True
    
    sent_signals[key] = current_time
    return False

# 主监控循环
def main():
    print("=" * 60)
    print("🚀 虚拟货币合约信号监控系统启动")
    print("=" * 60)
    print(f"📊 监控币种: {', '.join([s.split('-')[0] for s in SYMBOLS])}")
    print(f"⏱️  监控周期: {', '.join(TIMEFRAMES)}")
    print(f"🔄 扫描间隔: {SCAN_INTERVAL}秒")
    print("=" * 60)
    
    while True:
        try:
            print(f"\n🔍 开始扫描... {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
            
            for symbol in SYMBOLS:
                for timeframe in TIMEFRAMES:
                    signal = analyze_signals(symbol, timeframe)
                    
                    if signal:
                        if not is_signal_sent(symbol, timeframe, signal['direction']):
                            print(f"⚡ 发现信号: {symbol} {timeframe} {signal['direction']}")
                            send_wecom_notification(signal)
                        else:
                            print(f"⏭️  跳过重复信号: {symbol} {timeframe}")
                    
                    time.sleep(1)  # API限流保护
            
            print(f"✅ 本轮扫描完成,等待{SCAN_INTERVAL}秒...")
            time.sleep(SCAN_INTERVAL)
            
        except KeyboardInterrupt:
            print("\n👋 程序已停止")
            break
        except Exception as e:
            print(f"❌ 错误: {e}")
            time.sleep(60)

if __name__ == "__main__":
    main()