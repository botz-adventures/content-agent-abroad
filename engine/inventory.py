"""הצלבת יעדים: אתר (גיליון סטטוס) × תעופה (תעופה 2027 בוץ / מאסטר) × מדיה ב-Drive × תור הפרסומים.

קלט (תיקיית data/, נמשך דרך הקונקטורים לפני ההרצה):
  site_departures.json  – גיליון הסטטוס, לשונית "מועדים" (get_values)
  aviation_master.json  – "תעופה 2027 בוץ", לשונית "מאסטר" (get_values)
  media_inventory.json  – ספירת תמונות/סרטונים לכל תיקיית יעד (search_files)
  queue.json            – מאגר Make 223967 (data_store_record_list)
פלט: data/content_matrix.csv + data/content_matrix_alerts.txt

הרצה: python3 engine/inventory.py [YYYY-MM-DD]
"""
import csv, json, sys, datetime as dt
from pathlib import Path

D = Path(__file__).resolve().parent.parent / "data"
TODAY = dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else dt.date.today()

# שם יעד באתר -> שם בתעופה
AV = {"מדיירה": "MADIERA", "מרוקו": "MOROCCO", "וייטנאם": "VIETNAM", "סרי לנקה": "SRI LANKA",
      "יפן": "JAPAN", "מונטנגרו": "MONTANEGRO", "יוון": "GREECE", "בולגריה": "BULGARIA",
      "גיאורגיה": "GEORGIA", "גיאורגיה - חבל סוואנטי": "GEORGIA", "אלבניה": "ALBANIA",
      "סיישל": "SEYCHELLES", "פנמה": "PANAMA", "קניה": "KENIA", "קירגיזסטן": "KYRGYZSTAN",
      "טנזניה": "TANZANIA"}
CAT = {"אופניים": "BIKING", "הייקינג": "HIKING", "משפחות": "FAM", "שייט": "SAILING"}
# תיקיית מדיה -> יעד
MEDIA_KEY = {"פורטוגל - מדיירה": "מדיירה", "מדיירה פורטוגל": "מדיירה", "סרי לנקה אופניים חשמליים": "סרי לנקה",
             "יפן אופני הרים": "יפן", "סיישל שייט וצלילה": "סיישל", "פנמה שייט": "פנמה",
             "קניה אופניים": "קניה", "בולגריה פטריות": "בולגריה"}
PRIORITY = {"מקומות אחרונים": 0, "לקדם": 1, "עוד לא": 3, "לא לקדם": 9, "יצא": 9}


def d(s):
    try:
        return dt.datetime.strptime(s.strip(), "%d/%m/%Y").date()
    except Exception:
        return None


def num(s):
    s = str(s).replace("+", "").strip()
    return int(s) if s.isdigit() else 0


site = json.load(open(D / "site_departures.json"))["values"]
sh, site = site[0], site[1:]
av = json.load(open(D / "aviation_master.json"))["values"]
ah, av = av[0], av[1:]
media = json.load(open(D / "media_inventory.json"))
queue = json.load(open(D / "queue.json"))["records"]

# מדיה לפי יעד
mstat = {}
for m in media:
    k = MEDIA_KEY.get(m["folder"], m["folder"])
    s = mstat.setdefault(k, {"img": 0, "vid": 0, "stock": 0, "more": False, "latest": ""})
    s["img"] += num(m["images"]); s["vid"] += num(m["videos"]); s["stock"] += m["stock_or_ai"]
    s["more"] |= "+" in m["images"]; s["latest"] = max(s["latest"], m["latest"])

# תוכן שכבר פורסם / מתוזמן לפי יעד
qstat = {}
for r in queue:
    lab = r["data"]["label"]; dest = lab.split()[0]
    q = qstat.setdefault(dest, {"published": 0, "scheduled": 0, "hold": 0, "last": ""})
    st = r["data"]["status"]
    q["published" if st == "published" else "scheduled" if st == "approved" else "hold"] += 1
    q["last"] = max(q["last"], r["data"]["publish_at"][:10])

# תעופה – אינדקס לפי יעד
avrows = []
for r in av:
    r = r + [""] * (len(ah) - len(r))
    if r[0].strip():
        avrows.append({"dest": r[0].strip().upper(), "out": d(r[3]), "back": d(r[4]), "seats": r[6],
                       "status": r[7].strip(), "type": r[11].strip().upper(), "note": r[10].strip()[:60]})

rows, alerts, matched = [], [], set()
for r in site:
    r = r + [""] * (len(sh) - len(r))
    g = dict(zip(sh, r))
    dest, cat = g["יעד"].strip(), g["קטגוריה"].strip()
    out, back = d(g["יציאה"]), d(g["חזרה"])
    if not out or out < TODAY:
        continue
    days_left = (out - TODAY).days
    promo = g["מצב קידום"].strip()
    # התאמת טיסה: אותו יעד, יציאה עד יומיים הפרש, סוג תואם אם אפשר
    cands = [a for a in avrows if a["dest"] == AV.get(dest, "?") and a["out"] and abs((a["out"] - out).days) <= 2]
    typed = [a for a in cands if CAT.get(cat, "") and CAT[cat] in a["type"]]
    a = (typed or cands or [None])[0]
    if a:
        matched.add(id(a))
        flight = a["status"] or "לא ידוע"
        mism = []
        if a["out"] != out: mism.append(f"יציאה באתר {out:%d/%m} / בטיסה {a['out']:%d/%m}")
        if a["back"] and back and a["back"] != back: mism.append(f"חזרה באתר {back:%d/%m} / בטיסה {a['back']:%d/%m}")
        if mism: alerts.append(f"⚠️ {g['שם הטיול']}: " + "; ".join(mism))
    else:
        flight, mism = "אין שורה בתעופה", []
        if promo in ("לקדם", "מקומות אחרונים"):
            alerts.append(f"❓ {g['שם הטיול']} {out:%d/%m/%y}: בקידום באתר אבל אין שורת טיסה בטבלת התעופה")
    ms = mstat.get(dest.split(" - ")[0], {"img": 0, "vid": 0, "stock": 0, "more": False, "latest": ""})
    real = ms["img"] - ms["stock"]
    media_lvl = "עשיר" if real >= 300 or ms["more"] else "בינוני" if real >= 60 else "דל" if real > 0 or ms["vid"] else "אין"
    q = qstat.get(dest, {"published": 0, "scheduled": 0, "hold": 0, "last": ""})
    # ציון עדיפות: מצב קידום, טיסה מוזמנת, מדיה, כמה תוכן כבר יש
    score = PRIORITY.get(promo, 5) * 10
    score += 0 if flight == "הוזמן" else 4
    score += {"עשיר": 0, "בינוני": 2, "דל": 6, "אין": 20}[media_lvl]
    score += 3 * (q["published"] + q["scheduled"])
    rows.append({"עדיפות": score, "יעד": dest, "קטגוריה": cat, "טיול": g["שם הטיול"], "יציאה": f"{out:%d/%m/%Y}",
                 "ימים ליציאה": days_left, "חג": g["חג"], "סטטוס באתר": g["סטטוס"], "מצב קידום": promo,
                 "טיסה": flight, "מושבים בטיסה": a["seats"] if a else "", "פער אתר/טיסה": "; ".join(mism),
                 "תמונות (אמיתיות)": f"{max(real,0)}{'+' if ms['more'] else ''}", "סרטונים": f"{ms['vid']}{'+' if ms['more'] else ''}",
                 "מלאי/AI": ms["stock"], "רמת מדיה": media_lvl, "פורסם": q["published"], "מתוזמן": q["scheduled"],
                 "בהמתנה": q["hold"], "קישור": g.get("מזהה דף", "")})
    if promo in ("לקדם", "מקומות אחרונים") and media_lvl in ("דל", "אין"):
        alerts.append(f"📷 {dest} ({cat}) בקידום אבל המדיה {media_lvl} – צריך תמונות/סרטונים אמיתיים")

for a in avrows:
    if id(a) not in matched and a["out"] and a["out"] >= TODAY and a["status"] == "הוזמן":
        if a["dest"] not in AV.values() or "YOGA" in a["type"]:
            continue  # יעדים של מחלקות אחרות (איטליה, אוסטריה...) – לא בגיליון החו"ל
        alerts.append(f"✈️ טיסה מוזמנת בלי מועד באתר: {a['dest']} {a['type']} {a['out']:%d/%m/%Y} ({a['seats']} מושבים)")

rows.sort(key=lambda x: (x["עדיפות"], x["ימים ליציאה"]))
with open(D / "content_matrix.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
(D / "content_matrix_alerts.txt").write_text("\n".join(alerts), encoding="utf-8")
print(f"{len(rows)} מועדים עתידיים, {len(alerts)} התראות")
for r in rows[:12]:
    print(r["עדיפות"], r["יעד"], r["קטגוריה"], r["יציאה"], r["מצב קידום"], r["טיסה"], r["רמת מדיה"], r["פורסם"] + r["מתוזמן"])
print("\n".join(alerts))
