key = f"{symbol}-{vol}-{round(price, 2)}"
                    if key in seen:
                        continue
                    seen.add(key)

                    msg = (
                        f"📈 إشارة تنفيذ كميات على عقد {side} 📈\n"
                        f"════════════════════════\n"
                        f"🆔 رمز العقد: {symbol}\n"
                        f"📆 تاريخ الانتهاء: {expiry}\n"
                        f"🎯 السترايك: {strike}\n"
                        f"💹 السعر الحالي: {price} $\n"
                        f"📦 الكمية المنفذة: {vol}\n"
                        f"قاما: {gamma}\n"
                        f"════════════════════════\n\n"
                        f"{st}\n"
                        f"{gm}"
                    )
                    send_tg(msg)
                    print(f"Sent alert: {symbol} | vol={vol} | price={price} | calls={calls_today}")

        time.sleep(POLL_SECONDS)


if name == "main":
    main()
