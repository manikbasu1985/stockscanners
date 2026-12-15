import pathlib
f = pathlib.Path(__file__).with_name("local_keys.py")
a, s = (input(n + ": ").strip().strip("\"'") for n in ("APP_ID", "SECRET"))
f.write_text(f"APP_ID = {a!r}\nSECRET = {s!r}\n", encoding="utf-8")
import config
print("Saved", f, "| lengths:", len(config.APP_ID), len(config.SECRET))
