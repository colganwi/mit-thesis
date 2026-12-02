"""Build bib/embryo.bib from the reference lists of the mouse embryo preprint.

Each numbered reference is matched to BibTeX metadata fetched by DOI (doi.org content negotiation; responses are
cached in bib/.doi_cache.json so re-runs are offline). Keys already used in other thesis .bib files for the same DOI
are reused, so a paper cited in several chapters appears once in the reference list.

Writes:
  bib/embryo.bib            BibTeX entries
  bib/embryo_refmap.json    {"main": {number: key}, "supp": {number: key}} for scripts/extract_embryo_chapter.py

Usage: python3 -I scripts/build_embryo_bib.py [preprint.pdf]
"""

import json
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pdftext import UNICODE, read_blocks  # noqa: E402

THESIS = Path(__file__).resolve().parent.parent
BIB = THESIS / "bib"
CACHE = BIB / ".doi_cache.json"
MAIN_REF_PAGES = range(12, 23)
SUPP_REF_PAGES = range(84, 85)
DROP_FIELDS = {"url", "ISSN", "issn", "ISBN", "isbn", "month", "publisher", "abstractNote", "note"}
PREPRINT_SERVERS = {"10.1101/": "bioRxiv", "10.64898/": "bioRxiv", "10.48550/": "arXiv"}
EXTRA_CHARS = {"‐": "-", "‑": "-", "\u2009": " ", "\u202f": " ", "\u00ad": "", "\u00a0": " "}
ACCENTS = {"\u0301": "'", "\u0300": "`", "\u0308": '"', "\u0302": "^", "\u0303": "~", "\u030a": "r ", "\u0327": "c ",
           "\u030c": "v ", "\u0328": "k ", "\u0306": "u ", "\u0304": "="}
SPECIAL_LETTERS = {"Ø": "{\\O}", "ø": "{\\o}", "Ł": "{\\L}", "ł": "{\\l}", "ß": "{\\ss}", "Æ": "{\\AE}", "æ": "{\\ae}"}


def ascii_names(value):
    """Accented letters in author names -> LaTeX accents ({\\'E}douard), so the style can abbreviate given names."""
    out = []
    for c in unicodedata.normalize("NFD", value):
        if c in ACCENTS and out:
            base = out.pop()
            out.append("{\\" + ACCENTS[c] + base + "}" if ACCENTS[c][-1] != " " else "{\\" + ACCENTS[c].strip() + "{" + base + "}}")
        else:
            out.append(SPECIAL_LETTERS.get(c, c))
    return unicodedata.normalize("NFC", "".join(out))


def parse_references(pdf, pages, marker):
    """Numbered reference list -> {number: text}, starting after the block that begins with `marker`."""
    refs, on, cur = {}, False, None
    for b in read_blocks(pdf, pages):
        text = "".join(l.text.strip() + ("" if l.text.strip().endswith(("-", "/")) else " ") for l in b.lines).strip()
        if text.upper().startswith(marker):
            on = True
            continue
        if not on:
            continue
        m = re.match(r"(\d+)\.\s+(.*)", text)
        if m:
            cur = int(m.group(1))
            refs[cur] = m.group(2)
        elif cur:
            refs[cur] += " " + text
    return refs


def doi_of(text):
    m = re.search(r"https?://doi\.org/(\S+?)\.?$", text.strip()) or re.search(r"doi\.org/(\S+)", text)
    return re.sub(r"^DOI(%20|\s)", "", m.group(1)).rstrip(".") if m else None


def fetch(doi, cache):
    if doi not in cache:
        for attempt in range(3):
            r = subprocess.run(["curl", "-sL", "-m", "30", "-H", "Accept: application/x-bibtex", f"https://doi.org/{doi}"],
                               capture_output=True, text=True)
            if r.stdout.strip().startswith("@"):
                cache[doi] = r.stdout.strip()
                break
            time.sleep(2)
        else:
            cache[doi] = None
        CACHE.write_text(json.dumps(cache, indent=1, ensure_ascii=False))
        time.sleep(0.3)
    return cache[doi]


def parse_bibtex(entry):
    """Minimal parser for the one-line BibTeX returned by doi.org: (type, {field: value})."""
    m = re.match(r"\s*@(\w+)\{[^,]*,(.*)\}\s*$", entry, re.S)
    etype, body = m.group(1).lower(), m.group(2)
    fields, i = {}, 0
    while i < len(body):
        m = re.compile(r"\s*([A-Za-z_]+)\s*=\s*").match(body, i)
        if not m:
            break
        name, i = m.group(1), m.end()
        if body[i] == "{":
            depth, j = 0, i
            while True:
                depth += {"{": 1, "}": -1}.get(body[j], 0)
                j += 1
                if depth == 0:
                    break
            value, i = body[i + 1:j - 1], j
        else:
            j = body.find(",", i)
            j = len(body) if j < 0 else j
            value, i = body[i:j].strip(), j
        fields[name] = value
        i = body.find(",", i) + 1 if body.find(",", i) >= 0 else len(body)
    return etype, fields


def latexify(value):
    value = unicodedata.normalize("NFC", value)
    value = re.sub(r"</?(i|em)>", "", value)
    value = re.sub(r"</?(b|sub|sup|scp)>", "", value)
    value = value.replace("&amp;", r"\&").replace("&lt;", "<").replace("&gt;", ">")
    out = []
    for c in value:
        if c in EXTRA_CHARS:
            out.append(EXTRA_CHARS[c])
        elif c in "–—":
            out.append("--")
        elif ord(c) > 127 and unicodedata.normalize("NFKD", c).encode("latin-1", "ignore") == b"" and c in UNICODE:
            out.append(UNICODE[c])
        else:
            out.append(c)
    value = "".join(out)
    value = re.sub(r"(?<!\\)([&_#%])", r"\\\1", value)  # LaTeX specials (also in DOIs, printed as text)
    return value


def fill_from_text(fields, text):
    """Fill missing author/title/year from the paper's own reference text: 'Authors (year). Title. Source'."""
    m = re.match(r"(.+?)\s+\((\d{4})\)\.\s+(.+?)\.\s", text)
    if not m:
        return
    authors, year, title = m.groups()
    if "author" not in fields:
        names = re.split(r",\s+(?:and\s+)?|\s+and\s+", authors.replace(", et al.", ""))
        pairs = [f"{names[i]}, {names[i + 1]}" for i in range(0, len(names) - 1, 2)]
        fields["author"] = latexify(" and ".join(pairs) + (" and others" if "et al." in authors else ""))
    fields.setdefault("title", latexify(title))
    fields.setdefault("year", year)


def make_key(fields, used):
    author = fields.get("author", "").split(" and ")[0] or "anon"
    last = author.split(",")[0] if "," in author else (author.split() or ["anon"])[-1]
    last = re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", last).encode("ascii", "ignore").decode().lower()) or "anon"
    word = next((w for w in re.findall(r"[A-Za-z]+", fields.get("title", "")) if len(w) > 3), "x").lower()
    key = f"{last}{fields.get('year', '')}{word}"
    base, n = key, 2
    while key in used:
        key, n = f"{base}{n}", n + 1
    used.add(key)
    return key


BIB_ORDER = ["pycea.bib", "embryo.bib", "petracer.bib"]  # a .bib reuses entries only from files earlier in this list


def existing_keys(own="embryo.bib"):
    """(DOI -> key from earlier .bib files in BIB_ORDER, all keys used by the other .bib files)."""
    keys, used = {}, set()
    earlier = BIB_ORDER[:BIB_ORDER.index(own)]
    for bib in BIB.glob("*.bib"):
        if bib.name == own:
            continue
        if bib.name not in earlier:
            used.update(re.findall(r"@\w+\{([^,]+),", bib.read_text(encoding="utf-8")))
            continue
        for m in re.finditer(r"@\w+\{([^,]+),(.*?)\n\}", bib.read_text(encoding="utf-8"), re.S):
            used.add(m.group(1))
            d = re.search(r"\bdoi\s*=\s*\{([^}]*)\}", m.group(2), re.I)
            if d:
                keys[d.group(1).replace("\\_", "_").lower()] = m.group(1)
    return keys, used


def main(pdf):
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    lists = {"main": parse_references(pdf, MAIN_REF_PAGES, "REFERENCES"),
             "supp": parse_references(pdf, SUPP_REF_PAGES, "SUPPLEMENTAL REFERENCES")}
    print(f"Parsed {len(lists['main'])} main and {len(lists['supp'])} supplemental references")
    reuse, used = existing_keys()  # keys must be unique across all thesis .bib files
    by_doi, entries, refmap, failed = {}, [], {"main": {}, "supp": {}}, []
    for which, refs in lists.items():
        for num, text in sorted(refs.items()):
            doi = doi_of(text)
            if doi and doi.lower() in by_doi:
                refmap[which][num] = by_doi[doi.lower()]
                continue
            if doi and doi.lower() in reuse:
                key = by_doi[doi.lower()] = refmap[which][num] = reuse[doi.lower()]
                continue
            raw = fetch(doi, cache) if doi else None
            if raw:
                etype, fields = parse_bibtex(raw)
                fields = {k: latexify(v) for k, v in fields.items() if k not in DROP_FIELDS}
                if "author" in fields:
                    fields["author"] = ascii_names(fields["author"])
                fields["doi"] = fields.pop("DOI", doi)
                if "title" in fields:
                    fields["title"] = "{" + fields["title"] + "}"  # keep capitalization (PEtracer, CRISPR, ...)
                if etype in ("inbook", "incollection"):
                    etype = "incollection"
                    if "journal" in fields:
                        fields["booktitle"] = fields.pop("journal")
                if etype not in ("article", "book", "inproceedings", "incollection", "misc"):
                    etype = "misc"
                if etype == "article" and "journal" not in fields:
                    etype = "misc"  # preprints: bioRxiv etc.
                if etype == "misc" and "journal" not in fields and "booktitle" not in fields:
                    server = next((v for k, v in PREPRINT_SERVERS.items() if doi.startswith(k)), "Preprint")
                    fields["howpublished"] = server
                fill_from_text(fields, text)
            else:
                failed.append((which, num, text[:80]))
                etype, fields = "misc", {"note": latexify(text)}
            key = make_key(fields, used)
            if doi:
                by_doi[doi.lower()] = key
            refmap[which][num] = key
            body = ",\n".join(f"  {k}={{{v}}}" for k, v in fields.items())
            entries.append(f"@{etype}{{{key},\n{body}\n}}\n")
    (BIB / "embryo.bib").write_text("% GENERATED by scripts/build_embryo_bib.py -- do not edit by hand\n\n" + "\n".join(entries), encoding="utf-8")
    (BIB / "embryo_refmap.json").write_text(json.dumps(refmap, indent=1))
    odd = sorted({c for e in entries for c in e if ord(c) > 255})
    if odd:
        print("Warning: characters pdflatex may not support:", odd)
    print(f"Wrote {len(entries)} entries to bib/embryo.bib ({sum(len(v) for v in refmap.values())} references mapped)")
    for f in failed:
        print("No metadata (kept as text):", f)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else str(THESIS / "context" / "chapter2" / "Colgan_Koblan_2026_biorxiv.pdf"))
