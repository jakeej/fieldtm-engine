from pathlib import Path
import shutil

path = Path(r"C:\FieldTM\tm_engine.py")
shutil.copy2(path, Path(r"C:\FieldTM\tm_engine.py.bak_repair"))
text = path.read_text(encoding="utf-8")

# Replace any hardcoded stale sender number
text = text.replace("+17372324091", "+17079405493").replace("17372324091", "17079405493")

# Ensure fallback sender defaults to +17079405493 if env var is empty
old_fallback = 'os.getenv("TWILIO_FROM_NUMBER", "")'
if old_fallback in text:
    text = text.replace(old_fallback, 'os.getenv("TWILIO_FROM_NUMBER", "+17079405493")')

path.write_text(text, encoding="utf-8")
print("PATCHED_TM_ENGINE_OK")