from pathlib import Path
import shutil

path = Path(r"C:\FieldTM\tm_engine.py")
shutil.copy2(path, Path(r"C:\FieldTM\tm_engine.py.bak_price299"))

text = path.read_text(encoding="utf-8")
replacements = [
    ("($149/mo)", "($299/mo)"),
    ("$149/mo", "$299/mo"),
    ('"unit_amount": 14900', '"unit_amount": 29900'),
    ("'unit_amount': 14900", "'unit_amount': 29900"),
]

for old, new in replacements:
    text = text.replace(old, new)

path.write_text(text, encoding="utf-8")
print("Updated $149 / 14900 -> $299 / 29900 in tm_engine.py.")
