def format_time_clean(ts):
  # تحويل طابع الوقت العالمي إلى توقيت مصر (UTC+2) وتنسيقه مثل 9:18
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
      "☁️ **تم نقل البوت إلى السحابة (PythonAnywhere) بنجاح بتوقيت مصر!**"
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

if __name__ == "__main__":
  run_bot()
def format_time_clean(ts):
  # تحويل طابع الوقت العالمي إلى توقيت مصر (UTC+2) وتنسيقه مثل 9:18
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
      "☁️ **تم نقل البوت إلى السحابة (PythonAnywhere) بنجاح بتوقيت مصر!**"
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

if __name__ == "__main__":
  run_bot()
