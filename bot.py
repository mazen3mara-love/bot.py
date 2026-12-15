import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import random
import re
import socket
import ssl
import string
import threading
import time
import requests

# ==========================================
# 1. إعدادات التليجرام وفرق التوقيت لمصر (UTC+2)
# ==========================================
TELEGRAM_TOKEN = "9201719577:AAGIVaUrmCvkV1fH5vGDsZSp-n6BmwnA_Fw"
CHAT_ID = "376076040"
EGYPT_OFFSET = timedelta(hours=2)

def get_egypt_now():
  return datetime.utcnow() + EGYPT_OFFSET

# ==========================================
# 2. قائمة أزواج الفوركس الـ 28 من TradingView (مزود OANDA)
# ==========================================
PAIRS = [
    "OANDA:EURUSD",
    "OANDA:GBPUSD",
    "OANDA:USDJPY",
    "OANDA:AUDUSD",
    "OANDA:USDCAD",
    "OANDA:USDCHF",
    "OANDA:NZDUSD",
    "OANDA:EURJPY",
    "OANDA:GBPJPY",
    "OANDA:EURGBP",
    "OANDA:AUDJPY",
    "OANDA:EURAUD",
    "OANDA:GBPAUD",
    "OANDA:CADJPY",
    "OANDA:CHFJPY",
    "OANDA:AUDCAD",
    "OANDA:AUDCHF",
    "OANDA:AUDNZD",
    "OANDA:CADCHF",
    "OANDA:EURCAD",
    "OANDA:EURCHF",
    "OANDA:EURNZD",
    "OANDA:GBPCAD",
    "OANDA:GBPCHF",
    "OANDA:GBPNZD",
    "OANDA:NZDCAD",
    "OANDA:NZDCHF",
    "OANDA:NZDJPY",
]

ACTIVE_TRADES = {}
LAST_ALERT_TIME = {}
LAST_REPORT_TIME = time.time()
DATA_LOCK = threading.Lock()
SEND_LOCK = threading.Lock()

TRADE_HISTORY = []
CURRENT_DAY = get_egypt_now().strftime("%Y-%m-%d")

def send_telegram_message(text):
  base = "https://" + "api." + "telegram" + ".org/bot"
  url = base + TELEGRAM_TOKEN + "/sendMessage"
  payload = {"chat_id": CHAT_ID, "text": text, "parse_mode": "Markdown"}

  with SEND_LOCK:
    for attempt in range(3):
      try:
        res = requests.post(url, json=payload, timeout=5)
        if res.status_code == 200:
          time.sleep(0.4)
          return
      except Exception:
        time.sleep(0.5)

def get_daily_log_report():
  now_time = get_egypt_now().strftime("%I:%M %p")
  if not TRADE_HISTORY:
    return (
        f"📋 **سجل صفقات اليوم ({now_time})**\nلا توجد صفقات مسجلة حتى الآن."
    )

  wins = sum(1 for t in TRADE_HISTORY if "WIN" in t["status"])
  losses = sum(1 for t in TRADE_HISTORY if "LOSS" in t["status"])
  completed = wins + losses
  win_rate = (wins / completed * 100) if completed > 0 else 0.0

  lines = [
      f"📋 **سجل صفقات اليوم ({now_time})**",
      "━━━━━━━━━━━━━━━━━━━━",
  ]

  for idx, t in enumerate(TRADE_HISTORY, start=1):
    lines.append(
        f"{idx}. `{t['pair']}` | `{t['time']}` | `{t['dir']:<4}` |"
        f" {t['status']}"
    )

  lines.append("━━━━━━━━━━━━━━━━━━━━")
  lines.append(
      f"📊 **الإجمالي:** `{completed}` | **ربح:** `{wins}` ✅ |"
      f" **خسارة:** `{losses}` ❌ | **النسبة:** `{win_rate:.0f}%`"
  )

  full_text = "\n".join(lines)
  if len(full_text) > 3900:
    header = lines[:2]
    footer = lines[-2:]
    recent_trades = lines[2:-2][-45:]
    full_text = "\n".join(
        header + ["... (صفقات سابقة) ..."] + recent_trades + footer
    )

  return full_text

# ==========================================
# 3. محرك اتصال WebSocket مدمج ببايثون القياسية
# ==========================================
class NativeWebSocket:

  def __init__(self, host, path, origin):
    raw_sock = socket.create_connection((host, 443), timeout=6)
    context = ssl.create_default_context()
    self.sock = context.wrap_socket(raw_sock, server_hostname=host)
    key = base64.b64encode(os.urandom(16)).decode()
    req = (
        f"GET {path} HTTP/1.1\r\n"
        f"Host: {host}\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        "Sec-WebSocket-Version: 13\r\n"
        f"Origin: {origin}\r\n\r\n"
    )
    self.sock.sendall(req.encode())
    resp = b""
    while b"\r\n\r\n" not in resp:
      chunk = self.sock.recv(1024)
      if not chunk:
        break
      resp += chunk

  def send(self, text):
    payload = text.encode("utf-8")
    length = len(payload)
    mask = os.urandom(4)
    header = bytearray([0x81])
    if length < 126:
      header.append(0x80 | length)
    elif length < 65536:
      header.append(0x80 | 126)
      header.extend(length.to_bytes(2, "big"))
    else:
      header.append(0x80 | 127)
      header.extend(length.to_bytes(8, "big"))
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    self.sock.sendall(header + mask + masked)

  def _recv_exact(self, n):
    buf = bytearray()
    while len(buf) < n:
      chunk = self.sock.recv(n - len(buf))
      if not chunk:
        raise ConnectionError("Closed")
      buf.extend(chunk)
    return bytes(buf)

  def recv(self):
    header = self._recv_exact(2)
    length = header[1] & 0x7F
    if length == 126:
      length = int.from_bytes(self._recv_exact(2), "big")
    elif length == 127:
      length = int.from_bytes(self._recv_exact(8), "big")
    data = self._recv_exact(length)
    return data.decode("utf-8", errors="ignore")

  def close(self):
    try:
      self.sock.close()
    except Exception:
      pass

def generate_session(prefix):
  rand_str = "".join(random.choices(string.ascii_lowercase, k=12))
  return f"{prefix}_{rand_str}"

def create_tv_msg(func, param_list):
  msg = json.dumps({"m": func, "p": param_list}, separators=(",", ":"))
  return f"~m~{len(msg)}~m~{msg}"

def get_tv_candles(symbol, timeframe="1", bars=150):
  host = "data." + "tradingview" + ".com"
  origin = "https://" + "www." + "tradingview" + ".com"
  ws = NativeWebSocket(host, "/socket.io/websocket", origin)

  chart_session = generate_session("cs")
  ws.send(create_tv_msg("chart_create_session", [chart_session, ""]))
  ws.send(
      create_tv_msg(
          "resolve_symbol",
          [
              chart_session,
              "sds_sym_1",
              f'={{"symbol":"{symbol}","adjustment":"splits"}}',
          ],
      )
  )
  ws.send(
      create_tv_msg(
          "create_series",
          [chart_session, "sds_1", "s1", "sds_sym_1", timeframe, bars, ""],
      )
  )

  candles = []
  start_wait = time.time()
  while time.time() - start_wait < 5:
    raw = ws.recv()
    if '"s":[' in raw:
      packets = re.split(r"~m~\d+~m~", raw)
      for pkt in packets:
        if pkt.startswith("{") and '"s":[' in pkt:
          data = json.loads(pkt)
          series = data["p"][1]["sds_1"]["s"]
          for item in series:
            v = item["v"]
            candles.append((v[0], v[1], v[2], v[3], v[4]))
      if candles:
        break
  ws.close()
  return candles

def calculate_psar(highs, lows, closes, step=0.01, max_step=0.2):
  length = len(closes)
  psar = [0.0] * length
  bull = True
  af = step
  ep = highs[0]
  psar[0] = lows[0]

  for i in range(1, length):
    psar[i] = psar[i - 1] + af * (ep - psar[i - 1])
    if bull:
      if lows[i] < psar[i]:
        bull = False
        psar[i] = ep
        ep = lows[i]
        af = step
      else:
        if highs[i] > ep:
          ep = highs[i]
          af = min(af + step, max_step)
        psar[i] = min(psar[i], lows[i - 1])
        if i >= 2:
          psar[i] = min(psar[i], lows[i - 2])
    else:
      if highs[i] > psar[i]:
        bull = True
        psar[i] = ep
        ep = highs[i]
        af = step
      else:
        if lows[i] < ep:
          ep = lows[i]
          af = min(af + step, max_step)
        psar[i] = max(psar[i], highs[i - 1])
        if i >= 2:
          psar[i] = max(psar[i], highs[i - 2])
  return psar
def format_time_clean(ts):
  dt = datetime.utcfromtimestamp(ts) + EGYPT_OFFSET
  return f"{dt.strftime('%I').lstrip('0') or '12'}:{dt.strftime('%M')}"

def check_pair(symbol):
  try:
    candles = get_tv_candles(symbol, timeframe="1", bars=150)
    if len(candles) < 100:
      return "بيانات ناقصة"

    times = [c[0] for c in candles]
    opens = [c[1] for c in candles]
    highs = [c[2] for c in candles]
    lows = [c[3] for c in candles]
    closes = [c[4] for c in candles]

    sar = calculate_psar(highs, lows, closes, step=0.01, max_step=0.2)

    clean_name = symbol.replace("OANDA:", "")
    formatted_pair = f"{clean_name[:3].capitalize()}-{clean_name[3:].lower()}"
    now_ts = time.time()

    with DATA_LOCK:
      # 1. متابعة الصفقات المفتوحة وتسجيل كل صفقة بشكل مستقل
      if symbol in ACTIVE_TRADES:
        trade = ACTIVE_TRADES[symbol]
        hist_idx = trade["history_idx"]
        target_ts = trade["c3_ts"] if trade["stage"] == 3 else trade["c6_ts"]

        if target_ts in times[:-1]:
          idx = times.index(target_ts)
          c_open = opens[idx]
          c_close = closes[idx]

          is_win = (trade["direction"] == "Buy" and c_close > c_open) or (
              trade["direction"] == "Sell" and c_close < c_open
          )

          if trade["stage"] == 3:
            if is_win:
              TRADE_HISTORY[hist_idx]["status"] = "✅ WIN (1)"
              msg = (
                  "```\n"
                  "⬛🟩 WIN 🟩⬛\n"
                  f"{formatted_pair}\n"
                  "```"
              )
              send_telegram_message(msg)
              print(f"✅ [WIN 1] {formatted_pair}")
              del ACTIVE_TRADES[symbol]
              return "OK"
            else:
              TRADE_HISTORY[hist_idx]["status"] = "❌ LOSS (1)"
              loss_msg = (
                  "```\n"
                  "⬛🟥 LOSS 🟥⬛\n"
                  f"{formatted_pair}\n"
                  "```"
              )
              send_telegram_message(loss_msg)
              print(f"❌ [LOSS 1] {formatted_pair}")

              sar_still_valid = (
                  trade["direction"] == "Buy" and sar[-1] < closes[-1]
              ) or (trade["direction"] == "Sell" and sar[-1] > closes[-1])

              if sar_still_valid:
                candle6_time = format_time_clean(trade["c6_ts"])
                TRADE_HISTORY.append({
                    "pair": formatted_pair,
                    "time": candle6_time,
                    "dir": trade["direction"],
                    "status": "⏳ صفقه ٢...",
                })
                trade["stage"] = 6
                trade["history_idx"] = len(TRADE_HISTORY) - 1

                color_icon = "🟩" if trade["direction"] == "Buy" else "🟥"
                msg = (
                    "```\n"
                    f"{color_icon} صفقه ٢ {color_icon}\n"
                    f"{trade['direction']}\n"
                    f"{formatted_pair}\n"
                    f"{candle6_time}\n"
                    "```"
                )
                send_telegram_message(msg)
                print(f"⚠️ [صفقه ٢] {formatted_pair} عند {candle6_time}")
                return "OK"
              else:
                print(f"🛑 [إلغاء صفقه ٢] {formatted_pair}")
                del ACTIVE_TRADES[symbol]
                return "OK"

          elif trade["stage"] == 6:
            if is_win:
              TRADE_HISTORY[hist_idx]["status"] = "✅ WIN (2)"
              msg = (
                  "```\n"
                  "⬛🟩 WIN 🟩⬛\n"
                  f"{formatted_pair}\n"
                  "```"
              )
              send_telegram_message(msg)
              print(f"✅ [WIN 2] {formatted_pair}")
            else:
              TRADE_HISTORY[hist_idx]["status"] = "❌ LOSS (2)"
              msg = (
                  "```\n"
                  "⬛🟥 LOSS 🟥⬛\n"
                  f"{formatted_pair}\n"
                  "```"
              )
              send_telegram_message(msg)
              print(f"❌ [LOSS 2] {formatted_pair}")

            del ACTIVE_TRADES[symbol]
            return "OK"

        elif now_ts - trade["start_ts"] > 480:
          TRADE_HISTORY[hist_idx]["status"] = "⚠️ غير متاح"
          del ACTIVE_TRADES[symbol]
          return "OK"

      # 2. البحث عن أول نقطة جديدة من بيانات TradingView الحية
      if symbol not in ACTIVE_TRADES:
        if now_ts - LAST_ALERT_TIME.get(symbol, 0) < 360:
          return "OK"

        latest_candle_ts = times[-1]

        if (now_ts - latest_candle_ts) > 75:
          return "OK"

        is_first_bull = (
            (sar[-1] < closes[-1])
            and (sar[-2] > closes[-2])
            and (sar[-3] > closes[-3])
            and (sar[-4] > closes[-4])
        )

        is_first_bear = (
            (sar[-1] > closes[-1])
            and (sar[-2] < closes[-2])
            and (sar[-3] < closes[-3])
            and (sar[-4] < closes[-4])
        )

        c3_ts = latest_candle_ts + 120
        c6_ts = latest_candle_ts + 300
        candle3_time = format_time_clean(c3_ts)

        if is_first_bull:
          LAST_ALERT_TIME[symbol] = now_ts
          TRADE_HISTORY.append({
              "pair": formatted_pair,
              "time": candle3_time,
              "dir": "Buy",
              "status": "⏳ جاري...",
          })
          ACTIVE_TRADES[symbol] = {
              "direction": "Buy",
              "stage": 3,
              "start_ts": now_ts,
              "c3_ts": c3_ts,
              "c6_ts": c6_ts,
              "history_idx": len(TRADE_HISTORY) - 1,
          }
          msg = (
              "```\n"
              "🟩🟩🟩 Buy 🟩🟩🟩\n"
              f"{formatted_pair}\n"
              f"{candle3_time}\n"
              "```"
          )
          send_telegram_message(msg)
          print(f"🟢 [Buy] {formatted_pair} -> {candle3_time}")

        elif is_first_bear:
          LAST_ALERT_TIME[symbol] = now_ts
          TRADE_HISTORY.append({
              "pair": formatted_pair,
              "time": candle3_time,
              "dir": "Sell",
              "status": "⏳ جاري...",
          })
          ACTIVE_TRADES[symbol] = {
              "direction": "Sell",
              "stage": 3,
              "start_ts": now_ts,
              "c3_ts": c3_ts,
              "c6_ts": c6_ts,
              "history_idx": len(TRADE_HISTORY) - 1,
          }
          msg = (
              "```\n"
              "🟥🟥🟥 Sell 🟥🟥🟥\n"
              f"{formatted_pair}\n"
              f"{candle3_time}\n"
              "```"
          )
          send_telegram_message(msg)
          print(f"🔴 [Sell] {formatted_pair} -> {candle3_time}")

    return "OK"
  except Exception as e:
    return str(e)

def run_bot():
  global LAST_REPORT_TIME, CURRENT_DAY, TRADE_HISTORY
  print("🚀 تم تشغيل البوت على السحابة بنجاح (بتوقيت مصر)...")
  send_telegram_message(
      "☁️ **تم تشغيل البوت على السحابة (Render) بنجاح 24/7 بتوقيت مصر!**"
  )

  while True:
    now_egypt = get_egypt_now()

    today_str = now_egypt.strftime("%Y-%m-%d")
    if today_str != CURRENT_DAY:
      with DATA_LOCK:
        TRADE_HISTORY = []
      CURRENT_DAY = today_str

    if now_egypt.second == 5:
      now_str = now_egypt.strftime("%I:%M:%S")

      with ThreadPoolExecutor(max_workers=7) as executor:
        results = list(executor.map(check_pair, PAIRS))

      success_count = sum(1 for r in results if r == "OK")

      print(
          f"[{now_str}] ☁️ السحابة: تم فحص {success_count} من {len(PAIRS)} زوج"
          f" | سجل اليوم: {len(TRADE_HISTORY)}"
      )

      if time.time() - LAST_REPORT_TIME >= 600:
        send_telegram_message(get_daily_log_report())
        LAST_REPORT_TIME = time.time()
        print("📋 تم إرسال سجل صفقات اليوم المحدث إلى تليجرام.")

      time.sleep(45)
    else:
      time.sleep(0.5)

# ==========================================
# 4. خادم ويب مصغّر لإبقاء البوت نشطاً على Render
# ==========================================
class KeepAliveHandler(BaseHTTPRequestHandler):

  def do_GET(self):
    self.send_response(200)
    self.end_headers()
    self.wfile.write(b"Bot is running 24/7!")

  def log_message(self, format, *args):
    pass

def start_dummy_server():
  port = int(os.environ.get("PORT", 8080))
  server = HTTPServer(("0.0.0.0", port), KeepAliveHandler)
  server.serve_forever()

if __name__ == "__main__":
  threading.Thread(target=start_dummy_server, daemon=True).start()
  run_bot()
