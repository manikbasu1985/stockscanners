import argparse, datetime as dt
from core import data, engine

a = argparse.ArgumentParser()
a.add_argument("cmd", choices=["login","refresh","update","scan","backtest","export","weekly","alerts"])
a.add_argument("--scanner", default="momentum")
a.add_argument("--start", help="YYYY-MM-DD (weekly: default 90 days before end)")
a.add_argument("--end", help="YYYY-MM-DD (default today)")
a.add_argument("--loop", action="store_true", help="alerts: keep running on your PC")
x = a.parse_args()
if x.cmd == "login": data.login()
elif x.cmd == "refresh": data.refresh()
elif x.cmd == "update": data.update()
elif x.cmd == "alerts": engine.alerts(x.loop)
elif x.cmd == "weekly":
    end = x.end or str(dt.date.today())
    start = x.start or str(dt.date.fromisoformat(end) - dt.timedelta(days=90))
    data.update()
    for s in ("momentum", "pivot_setups"):
        engine.scan(s, start, end)
        engine.backtest(s, "2022-01-01", end)
    engine.export(start, end)
elif x.cmd == "export": engine.export(x.start or "", x.end or "")
else:
    if not x.start: a.error("--start is required")
    getattr(engine, x.cmd)(x.scanner, x.start, x.end)
