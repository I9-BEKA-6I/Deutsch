#!/usr/bin/env python3
"""Собирает сайт Wortschatz из репозитория.

  python3 scripts/sync.py [--db site-export.json]

1. Находит в images/ новые картинки и привязывает их к словам
   (имя файла: «der Hund — собака.jpg» или просто «Hund.jpg»).
2. Если передан экспорт словаря с сайта (--db), добавляет в words.json
   слова, созданные на сайте, и правки, сделанные на сайте.
3. Пишет words.json, WORDS.md и папку build/ для публикации:
   build/index.html, build/words.json, build/img/*.
"""
import json, re, shutil, sys, unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMAGES, BUILD = ROOT / "images", ROOT / "build"
EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg"}
FORMS = [("p3", "praesens"), ("prt", "praeteritum"), ("perf", "perfekt"),
         ("komp", "komparativ"), ("sup", "superlativ")]
FIELDS = ["id", "de", "article", "pos", "ru", "plural", "praesens", "praeteritum",
          "perfekt", "komparativ", "superlativ", "ex", "exRu", "tag", "image", "first"]


def fold(s):
    s = (s or "").strip().lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    return s


def slug(w):
    s = fold(((w.get("article") or "") + " " + w["de"]).strip())
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "wort"


def key(w):
    return ((w.get("article") or "") + "|" + (w.get("de") or "")).lower()


def fnv(s):
    # same as the page: FNV-1a over UTF-16 code units
    h = 0x811C9DC5
    b = s.encode("utf-16-le")
    for i in range(0, len(b), 2):
        h ^= b[i] | (b[i + 1] << 8)
        h = (h * 0x01000193) & 0xFFFFFFFF
    return format(h, "x")


def cf(site):
    f = site.get("forms") or {}
    vals = [site.get("de"), site.get("article"), site.get("pos"), site.get("ru"), site.get("plural"),
            *[f.get(k) for k, _ in FORMS], site.get("ex"), site.get("exRu"), site.get("tag"), site.get("file")]
    return "\u0001".join(v or "" for v in vals)


def parse_name(stem):
    stem = stem.replace("_", " ").strip()
    parts = re.split(r"\s+[—–-]\s+|\s*--\s*", stem, maxsplit=1)
    de, ru = parts[0].strip(), (parts[1].strip() if len(parts) > 1 else "")
    m = re.match(r"^(der|die|das)\s+(.+)$", de, re.I)
    art = m.group(1).lower() if m else ""
    if m:
        de = m.group(2).strip()
    de = re.sub(r"\s*\(\d+\)$|\s+\d+$", "", de)  # «Hund 2.jpg», «Hund (1).jpg»
    return art, de, ru


def to_site(w, file):
    forms = {k: w[n] for k, n in FORMS if w.get(n)}
    return {"id": w["id"], "de": w["de"], "article": w.get("article", ""), "pos": w.get("pos") or "other",
            "ru": w.get("ru", ""), "plural": w.get("plural", ""), "forms": forms, "ex": w.get("ex", ""),
            "exRu": w.get("exRu", ""), "tag": w.get("tag", ""), "file": file, **({"first": True} if w.get("first") else {})}


def from_site(d, w=None):
    w = dict(w or {})
    for k in ("de", "article", "pos", "ru", "plural", "ex", "exRu", "tag"):
        w[k] = d.get(k) or ""
    f = d.get("forms") or {}
    for k, n in FORMS:
        w[n] = f.get(k) or ""
    return w


def load_db(path):
    txt = Path(path).read_text(encoding="utf-8").strip()
    try:
        rows = json.loads(txt)
        rows = rows.get("docs", rows) if isinstance(rows, dict) else rows
    except json.JSONDecodeError:
        rows = [json.loads(l) for l in txt.splitlines() if l.strip().startswith("{")]
    return [r.get("data", r) for r in rows if isinstance(r, dict)]


def site_file(w):
    return f"img/{w['id']}.svg" if w.get("image", "").lower().endswith(".svg") else f"img/{w['id']}.jpg"


def main():
    args = sys.argv[1:]
    words = json.loads((ROOT / "words.json").read_text(encoding="utf-8"))
    report = []

    ids = set()
    for w in words:
        if not w.get("id"):
            base, n = slug(w), 2
            w["id"] = base
            while w["id"] in ids:
                w["id"] = f"{base}-{n}"; n += 1
        ids.add(w["id"])

    # 1. new pictures
    used = {w.get("image") for w in words}
    for p in sorted(IMAGES.iterdir() if IMAGES.exists() else []):
        rel = f"images/{p.name}"
        if p.suffix.lower() not in EXT:
            if p.name != ".gitkeep":
                report.append(f"пропущен файл {p.name}: нужен jpg, png, webp, gif или svg")
            continue
        if rel in used:
            continue
        art, de, ru = parse_name(p.stem)
        hit = [w for w in words if fold(w["de"]) == fold(de) and (not art or w.get("article") == art)]
        if hit:
            hit[0]["image"] = rel
            report.append(f"картинка {p.name} → {hit[0].get('article', '')} {hit[0]['de']}".replace("  ", " "))
        else:
            w = {"de": de, "article": art, "pos": "noun" if art else "", "ru": ru, "image": rel}
            base, n = slug(w), 2
            w["id"] = base
            while w["id"] in ids:
                w["id"] = f"{base}-{n}"; n += 1
            ids.add(w["id"]); words.append(w)
            report.append(f"новое слово из картинки: {p.name}")

    # 2. words and edits made on the site
    if "--db" in args:
        for d in load_db(args[args.index("--db") + 1]):
            if not d.get("de") or not d.get("ru"):
                continue
            hit = next((w for w in words if key(w) == key(d)), None)
            if hit is None:
                w = from_site(d, {"id": d.get("id") or slug(d)})
                if w["id"] in ids:
                    w["id"] = slug(d) + "-" + str(len(ids))
                ids.add(w["id"]); words.append(w)
                report.append(f"с сайта добавлено: {d.get('article', '')} {d['de']}".replace("  ", " "))
                continue
            site = to_site(hit, site_file(hit) if hit.get("image") else "")
            if d.get("repoHash") == fnv(cf(site)) and cf({**d, "file": site["file"]}) != cf(site):
                hit.update(from_site(d, hit))
                report.append(f"правка с сайта: {hit.get('article', '')} {hit['de']}".replace("  ", " "))

    todo = [w for w in words if not w.get("ru") or not w.get("pos")]
    for w in todo:
        report.append(f"НУЖНО ДОПОЛНИТЬ: {w['de']} (перевод или часть речи)")

    # 3. write words.json and WORDS.md
    clean = [{k: w[k] for k in FIELDS if w.get(k)} for w in words]
    (ROOT / "words.json").write_text(json.dumps(clean, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    write_md(clean)

    # 4. build/
    if BUILD.exists():
        shutil.rmtree(BUILD)
    (BUILD / "img").mkdir(parents=True)
    shutil.copy(ROOT / "site" / "index.html", BUILD / "index.html")
    site = []
    for w in clean:
        if not w.get("ru") or not w.get("pos"):
            continue
        file = ""
        if w.get("image") and (ROOT / w["image"]).exists():
            file = site_file(w)
            try:
                make_img(ROOT / w["image"], BUILD / file)
            except Exception as e:
                report.append(f"не удалось обработать {w['image']}: {e}")
                file = ""
        site.append(to_site(w, file))
    (BUILD / "words.json").write_text(json.dumps(site, ensure_ascii=False) + "\n", encoding="utf-8")

    # 5. тексты для Lesen
    tdir = ROOT / "texts"
    if "--stories" in args:  # рассказы, созданные ИИ на сайте, сохраняем в репозиторий
        for d in load_db(args[args.index("--stories") + 1]):
            if d.get("id") and d.get("text") and not (tdir / f"{d['id']}.json").exists():
                tdir.mkdir(exist_ok=True)
                (tdir / f"{d['id']}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
                report.append(f"рассказ с сайта сохранён: {d.get('title')}")
    texts = []
    for f in sorted(tdir.glob("*.json")) if tdir.exists() else []:
        try:
            t = json.loads(f.read_text(encoding="utf-8"))
            gaps = re.findall(r"\{\{(pick|type):[^}]*\}\}", t["text"])
            for q in t["questions"]:
                assert q.get("rfn") in ("richtig", "falsch", "nicht") or 0 <= q["answer"] < len(q["options"]), q["q"]
            assert gaps, "нет пропусков"
            texts.append(t)
        except Exception as e:
            report.append(f"текст {f.name} пропущен: {e}")
    texts.sort(key=lambda t: (t.get("order", 999), t.get("created", 0)))
    (BUILD / "texts.json").write_text(json.dumps(texts, ensure_ascii=False) + "\n", encoding="utf-8")

    pfile, passiv = ROOT / "grammatik" / "passiv.json", []
    if pfile.exists():
        for x in json.loads(pfile.read_text(encoding="utf-8")):
            if x.get("id") and x.get("man") and x.get("passiv"):
                passiv.append(x)
            else:
                report.append(f"Passiv: пропущено предложение без id/man/passiv: {x}")
    (BUILD / "passiv.json").write_text(json.dumps(passiv, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"предложений Passiv: {len(passiv)}")
    print(f"слов в репозитории: {len(clean)}, на сайт: {len(site)}, картинок: {sum(1 for s in site if s['file'])}, текстов Lesen: {len(texts)}")
    print("\n".join(report) or "изменений нет")


def make_img(src, dst):
    if src.suffix.lower() == ".svg":
        shutil.copy(src, dst); return
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    im.thumbnail((600, 600))
    im.save(dst, "JPEG", quality=82, optimize=True)


def write_md(words):
    POS = {"noun": "сущ.", "verb": "глагол", "adj": "прил.", "other": ""}
    esc = lambda s: (s or "").replace("|", "\\|")
    rows = sorted(words, key=lambda w: fold(w["de"]))
    out = ["# Мои немецкие слова", "", f"Всего слов: {len(rows)}. Список собирается автоматически из `words.json` — правьте там.", "",
           "| Слово | Перевод | Формы | Пример | Картинка |", "|---|---|---|---|---|"]
    for w in rows:
        word = f"**{esc(w.get('article', ''))} {esc(w['de'])}**".replace("** ", "**")
        forms = [f"мн. die {w['plural']}" if w.get("plural") else "",
                 ", ".join(w[n] for _, n in FORMS if w.get(n))]
        pic = f"[открыть](<{w['image']}>)" if w.get("image") else ""
        ex = f"{esc(w.get('ex'))}<br>*{esc(w.get('exRu'))}*" if w.get("ex") else ""
        out.append(f"| {word} <sub>{POS.get(w.get('pos'), '')}</sub> | {esc(w.get('ru'))} | {esc('; '.join(f for f in forms if f))} | {ex} | {pic} |")
    (ROOT / "WORDS.md").write_text("\n".join(out) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
