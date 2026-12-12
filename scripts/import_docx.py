#!/usr/bin/env python3
"""Импорт словаря из Word-файла в words.json.

  python3 scripts/import_docx.py source/Woerterbuch_Deutsch.docx

Формат строки в документе:
  der Tag, -e: день. Heute ist ein schöner Tag. (Сегодня прекрасный день.)
  fahren: ехать. fuhr / fährt / ist gefahren. Wir fahren nach Wien. (Мы едем в Вену.)
  der Arzt, ¨-e / die Ärztin, -nen: врач. Die Ärztin ist sehr nett. (Врач очень милая.)
Слово, которое уже есть в words.json, обновляется (картинка и id сохраняются).
"""
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TAG = "Учебник"
UML = {"a": "ä", "o": "ö", "u": "ü", "A": "Ä", "O": "Ö", "U": "Ü"}
ADJ_END = re.compile(r"(ый|ий|ой|ая|яя|ое|ее)$")


def umlaut(w):
    m = list(re.finditer(r"au|Au|[aouAOU]", w))
    if not m:
        return w
    m = m[-1]
    rep = ("äu" if m.group() == "au" else "Äu") if len(m.group()) == 2 else UML[m.group()]
    return w[:m.start()] + rep + w[m.end():]


def plural(word, spec):
    spec = spec.strip()
    if spec in ("", "(Pl.)"):
        return ""
    if spec == "-":
        return word
    if spec.startswith("¨"):
        return umlaut(word) + spec[1:].lstrip("-")
    if spec.startswith("-"):
        return word + spec[1:]
    return spec  # полная форма: «Themen»


def parse_noun(part):
    """'der Arzt, ¨-e' -> (article, de, plural, note)"""
    m = re.match(r"^(der|die|das)(?:/(der|die|das))?\s+([^,]+?)(?:,\s*(.+))?$", part.strip())
    if not m:
        return None
    art, art2, de, pl = m.groups()
    note = []
    if art2:
        note.append(f"{art}/{art2}")
    pl = (pl or "").strip()
    if pl == "(Pl.)" or de.endswith("(Pl.)"):
        de = de.replace("(Pl.)", "").strip()
        note.append("мн. ч.")
        pl = ""
    return art, de.strip(), plural(de.strip(), pl), note


def split_head(line):
    depth = 0
    for i, c in enumerate(line):
        depth += c == "("
        depth -= c == ")"
        if depth == 0 and line.startswith(": ", i):
            return line[:i], line[i + 2:]
    raise ValueError("нет двоеточия")


def parse(line):
    head, rest = split_head(line)
    m = re.search(r"\s*\(((?:[^()]|\([^()]*\))*)\)\s*$", rest)
    ex_ru = m.group(1).strip() if m else ""
    rest = rest[:m.start()] if m else rest
    m = re.match(r"^(.*?[^\s])\.\s+(?=[A-ZÄÖÜa-zäöü„\"0-9])(.*)$", rest)
    ru, ex = (m.group(1), m.group(2)) if m else (rest.rstrip("."), "")
    forms = {}
    m = re.match(r"^(.+?) / (.+?) / ((?:hat|ist)(?:/(?:hat|ist))? .+?)\.\s+(.*)$", ex)
    if m:
        forms = {"praeteritum": m.group(1), "praesens": m.group(2), "perfekt": m.group(3)}
        ex = m.group(4)

    notes = re.findall(r"\(([^()]*)\)", re.sub(r"\(Pl\.\)", "", head))
    head_clean = re.sub(r"\s*\((?!Pl\.\))[^()]*\)", "", head).strip()
    base = {"ru": ru.strip(), "ex": ex.strip(), "exRu": ex_ru, "tag": TAG}

    parts = [p.strip() for p in head_clean.split(" / ")]
    nouns = [parse_noun(p) for p in parts]
    out = []
    if all(nouns):
        for art, de, pl, note in nouns:
            n = note + notes
            out.append({"de": de, "article": art, "pos": "noun", "plural": pl,
                        **base, "ru": base["ru"] + (f" ({'; '.join(n)})" if n else "")})
        return out
    rus = [r.strip() for r in base["ru"].split(" / ")]
    if not forms and len(parts) > 1 and len(rus) == len(parts):  # «blau / gelb: синий / жёлтый»
        for de, ru in zip(parts, rus):
            pos = "adj" if ADJ_END.search(re.split(r"[,;(]", ru)[0].strip()) and " " not in de else "other"
            out.append({"de": de, "article": "", **base, "ru": ru, "pos": pos})
        return out
    w = {"de": head_clean, "article": "", **base}
    if notes:
        w["ru"] += f" ({'; '.join(notes)})"
    if forms:
        w.update(pos="verb", **forms)
    elif ADJ_END.search(re.split(r"[,;(]", ru)[0].strip()) and " " not in head_clean:
        w["pos"] = "adj"
    else:
        w["pos"] = "other"
    return [w]


def key(w):
    return ((w.get("article") or "") + "|" + w["de"]).lower()


def main():
    import docx
    src = sys.argv[1]
    lines = [p.text.strip() for p in docx.Document(src).paragraphs]
    lines = [l for l in lines if ": " in l and re.search(r"\)\s*$", l)]
    parsed, seen = [], {}
    for l in lines:
        try:
            items = parse(l)
        except Exception as e:
            print("не разобрано:", l, e)
            continue
        for w in items:
            k = key(w)
            if k in seen:  # повтор в учебнике с новым значением — добавляем перевод
                old = seen[k]
                if w["ru"] not in old["ru"]:
                    old["ru"] += "; " + w["ru"]
                continue
            seen[k] = w
            parsed.append(w)

    path = ROOT / "words.json"
    words = json.loads(path.read_text(encoding="utf-8"))
    by = {key(w): w for w in words}
    new, upd = [], 0
    for w in parsed:
        old = by.get(key(w))
        if old:
            keep = {k: old[k] for k in ("id", "image") if old.get(k)}
            old.clear(); old.update(w, **keep); upd += 1
        else:
            new.append(w)
    # слова учебника — в порядке учебника, остальные — после них
    order = {key(w): i for i, w in enumerate(parsed)}
    words = sorted(words + new, key=lambda w: order.get(key(w), 10**6))
    path.write_text(json.dumps(words, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    pos = {}
    for w in parsed:
        pos[w["pos"]] = pos.get(w["pos"], 0) + 1
    print(f"строк: {len(lines)}, слов: {len(parsed)}, новых: {len(new)}, обновлено: {upd}, по частям речи: {pos}")


if __name__ == "__main__":
    main()
