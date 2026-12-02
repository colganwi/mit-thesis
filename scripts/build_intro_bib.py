"""Build bib/intro.bib: the references cited only by Chapter 1 (the thesis introduction).

Unlike the chapter .bib files, this one is not extracted from a manuscript: the reference list lives in REFS below
as (citation key, plain-text reference). Each reference is resolved to a DOI with the Crossref bibliographic search
(cached in bib/.crossref_cache.json), then to BibTeX by doi.org content negotiation (cached in bib/.doi_cache.json),
so re-runs are offline. A reference whose DOI (or key) is already in another thesis .bib file is skipped with a note,
since one entry per paper must appear in the single reference list -- cite the existing key instead.

Usage: python3 -I scripts/build_intro_bib.py [--check]
"""

import json
import re
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_embryo_bib import (BIB, DROP_FIELDS, PREPRINT_SERVERS, ascii_names,  # noqa: E402
                              latexify, parse_bibtex)

CACHE = BIB / ".doi_cache.json"
CROSSREF_CACHE = BIB / ".crossref_cache.json"

# (key, reference text) for references resolved online, or (key, "@article{...}") for entries given verbatim --
# used for pre-DOI classics (Virchow, Conklin, Vogt, ...) that the Crossref/doi.org services do not index.
# Keys follow the convention of the other .bib files: lastname + year + first long word of the title.
REFS = [
    # --- 1. Omnis cellula e cellula -------------------------------------------------------------------------
    ("schwann1839mikroskopische", r"""@book{schwann1839mikroskopische,
  author={Schwann, Theodor},
  title={{Mikroskopische Untersuchungen \"uber die \"Ubereinstimmung in der Struktur und dem Wachsthum der Thiere und Pflanzen}},
  publisher={Sander},
  address={Berlin},
  year={1839}
}"""),
    ("remak1852ueber", r"""@article{remak1852ueber,
  author={Remak, Robert},
  title={{\"Uber extracellulare Entstehung thierischer Zellen und \"uber Vermehrung derselben durch Theilung}},
  journal={Archiv f\"ur Anatomie, Physiologie und wissenschaftliche Medicin},
  year={1852},
  pages={47--57}
}"""),
    ("raspail1825developpement", r"""@article{raspail1825developpement,
  author={Raspail, Fran\c{c}ois-Vincent},
  title={{D\'eveloppement de la f\'ecule dans les organes de fructification des c\'er\'eales, et analyse microscopique de la f\'ecule}},
  journal={Annales des Sciences Naturelles},
  volume={6},
  pages={224--239},
  year={1825},
  note={Carries the epigraph Omnis cellula e cellula, three decades before Virchow}
}"""),
    ("virchow1855cellular", "Virchow R. Cellular-Pathologie. Archiv fur pathologische Anatomie und Physiologie und fur klinische Medicin 1855;8:3-39."),
    ("virchow1858cellularpathologie", r"""@book{virchow1858cellularpathologie,
  author={Virchow, Rudolf},
  title={{Die Cellularpathologie in ihrer Begr\"undung auf physiologische und pathologische Gewebelehre}},
  publisher={August Hirschwald},
  address={Berlin},
  year={1858},
  note={Third edition, 1862: the law of continuous development is stated on pp. 22--25 and extended to pathological new growths in ch. 18, pp. 373--374}
}"""),
    ("bianconi2013estimation", "Bianconi E, Piovesan A, Facchin F, et al. An estimation of the number of cells in the human body. Annals of Human Biology 2013;40:463-471."),
    ("linder1965glucose", "Linder D, Gartler SM. Glucose-6-phosphate dehydrogenase mosaicism: utilization as a cell marker in the study of leiomyomas. Science 1965;150:67-69."),
    ("fialkow1967clonal", "Fialkow PJ, Gartler SM, Yoshida A. Clonal origin of chronic myelocytic leukemia in man. Proceedings of the National Academy of Sciences 1967;58:1468-1471."),
    ("nowell1976clonal", "Nowell PC. The clonal evolution of tumor cell populations. Science 1976;194:23-28."),
    ("lapidot1994cell", "Lapidot T, Sirard C, Vormoor J, et al. A cell initiating human acute myeloid leukaemia after transplantation into SCID mice. Nature 1994;367:645-648."),
    ("bonnet1997human", "Bonnet D, Dick JE. Human acute myeloid leukemia is organized as a hierarchy that originates from a primitive hematopoietic cell. Nature Medicine 1997;3:730-737."),
    ("nikzainal2012life", "Nik-Zainal S, Van Loo P, Wedge DC, et al. The life history of 21 breast cancers. Cell 2012;149:994-1007."),
    ("gerstung2020evolutionary", "Gerstung M, Jolly C, Leshchiner I, et al. The evolutionary history of 2,658 cancers. Nature 2020;578:122-128."),
    # --- 2. Cell fate mapping approaches --------------------------------------------------------------------
    ("conklin1905organ", r"""@article{conklin1905organ,
  author={Conklin, Edwin G.},
  title={{The organization and cell-lineage of the ascidian egg}},
  journal={Journal of the Academy of Natural Sciences of Philadelphia},
  volume={13},
  pages={1--119},
  year={1905}
}"""),
    ("spemann1924induktion", "Spemann H, Mangold H. Uber Induktion von Embryonalanlagen durch Implantation artfremder Organisatoren. Archiv fur mikroskopische Anatomie und Entwicklungsmechanik 1924;100:599-638."),
    ("vogt1929gestaltungsanalyse", "Vogt W. Gestaltungsanalyse am Amphibienkeim mit ortlicher Vitalfarbung. Wilhelm Roux' Archiv fur Entwicklungsmechanik der Organismen 1929;120:384-706."),
    ("lelievre1975mesenchymal", "Le Lievre CS, Le Douarin NM. Mesenchymal derivatives of the neural crest: analysis of chimaeric quail and chick embryos. Journal of Embryology and Experimental Morphology 1975;34:125-154."),
    ("sulston1977postembryonic", "Sulston JE, Horvitz HR. Post-embryonic cell lineages of the nematode Caenorhabditis elegans. Developmental Biology 1977;56:110-156."),
    ("price1987lineage", "Price J, Turner D, Cepko C. Lineage analysis in the vertebrate nervous system by retrovirus-mediated gene transfer. Proceedings of the National Academy of Sciences 1987;84:156-160."),
    ("feil1996ligand", "Feil R, Brocard J, Mascrez B, LeMeur M, Metzger D, Chambon P. Ligand-activated site-specific recombination in mice. Proceedings of the National Academy of Sciences 1996;93:10887-10890."),
    ("chai2000fate", "Chai Y, Jiang X, Ito Y, et al. Fate of the mammalian cranial neural crest during tooth and mandibular morphogenesis. Development 2000;127:1671-1679."),
    ("barker2007identification", "Barker N, van Es JH, Kuipers J, et al. Identification of stem cells in small intestine and colon by marker gene Lgr5. Nature 2007;449:1003-1007."),
    ("zong2005mosaic", "Zong H, Espinosa JS, Su HH, Muzumdar MD, Luo L. Mosaic analysis with double markers in mice. Cell 2005;121:479-492."),
    ("tabansky2013developmental", "Tabansky I, Lenarcic A, Draft RW, et al. Developmental bias in cleavage-stage mouse blastomeres. Current Biology 2013;23:21-31."),
    ("gao2014deterministic", "Gao P, Postiglione MP, Krieger TG, et al. Deterministic progenitor behavior and unitary production of neurons in the neocortex. Cell 2014;159:775-788."),
    ("salipante2006phylogenetic", "Salipante SJ, Horwitz MS. Phylogenetic fate mapping. Proceedings of the National Academy of Sciences 2006;103:5448-5453."),
    ("behjati2014genome", "Behjati S, Huch M, van Boxtel R, et al. Genome sequencing of normal cells reveals developmental lineages and mutational processes. Nature 2014;513:422-425."),
    # --- 3. Retrospective lineage barcoding -----------------------------------------------------------------
    ("lu2011tracking", "Lu R, Neff NF, Quake SR, Weissman IL. Tracking single hematopoietic stem cells in vivo using high-throughput sequencing in conjunction with viral genetic barcoding. Nature Biotechnology 2011;29:928-933."),
    ("naik2013diverse", "Naik SH, Perie L, Swart E, et al. Diverse and heritable lineage imprinting of early haematopoietic progenitors. Nature 2013;496:229-232."),
    ("salvadormartinez2019possible", "Salvador-Martinez I, Grillo M, Averof M, Telford MJ. Is it possible to reconstruct an accurate cell lineage using CRISPR recorders? eLife 2019;8:e40292."),
    # --- 4. Lineage tree reconstruction ---------------------------------------------------------------------
    ("camin1965method", "Camin JH, Sokal RR. A method for deducing branching sequences in phylogeny. Evolution 1965;19:311-326."),
    ("felsenstein1978cases", "Felsenstein J. Cases in which parsimony or compatibility methods will be positively misleading. Systematic Zoology 1978;27:401-410."),
    ("felsenstein1981evolutionary", "Felsenstein J. Evolutionary trees from DNA sequences: a maximum likelihood approach. Journal of Molecular Evolution 1981;17:368-376."),
    ("day1987computational", "Day WHE. Computational complexity of inferring phylogenies from dissimilarity matrices. Bulletin of Mathematical Biology 1987;49:461-467."),
    ("gascuel1997bionj", "Gascuel O. BIONJ: an improved version of the NJ algorithm based on a simple model of sequence data. Molecular Biology and Evolution 1997;14:685-695."),
    # --- 5. Learning cell state dynamics --------------------------------------------------------------------
    ("hormoz2016inferring", "Hormoz S, Singer ZS, Linton JM, Antebi YE, Shraiman BI, Elowitz MB. Inferring cell-state transition dynamics from lineage trees and endpoint single-cell measurements. Cell Systems 2016;3:419-433."),
    ("forrow2021lineageot", "Forrow A, Schiebinger G. LineageOT is a unified framework for lineage tracing and trajectory inference. Nature Communications 2021;12:4940."),
    ("lange2022cellrank", "Lange M, Bergen V, Klein M, et al. CellRank for directed single-cell fate mapping. Nature Methods 2022;19:159-170."),
    ("klein2025mapping", "Klein D, Palla G, Lange M, et al. Mapping cells through time and space with moscot. Nature 2025;638:1065-1075."),
    ("gowri2026learning", "Gowri G, Fishman N, Colgan WN, et al. Learning developmental dynamics from lineage context. arXiv 2026."),
    # --- added while filling citations into the drafted chapter ---------------------------------------------
    ("stahl2016visualization", "Stahl PL, Salmen F, Vickovic S, et al. Visualization and analysis of gene expression in tissue sections by spatial transcriptomics. Science 2016;353:78-82."),
    ("luquette2022single", "Luquette LJ, Miller MB, Zhou Z, et al. Single-cell genome sequencing of human neurons identifies somatic point mutation and indel enrichment in regulatory elements. Nature Genetics 2022;54:1564-1574."),
    ("gaiti2019epigenetic", "Gaiti F, Chaligne R, Gu H, et al. Epigenetic evolution and lineage histories of chronic lymphocytic leukaemia. Nature 2019;569:576-580."),
    ("lamanno2018rna", "La Manno G, Soldatov R, Zeisel A, et al. RNA velocity of single cells. Nature 2018;560:494-498."),
    ("scherer2025clonal", "Scherer M, Singh I, Braun MM, et al. Clonal tracing with somatic epimutations reveals dynamics of blood ageing. Nature 2025;643:478-487."),
    # Cited in the conclusions (Chapter 5), not the introduction.
    ("battich2020sequencing", "Battich N, Beumer J, de Barbanson B, et al. Sequencing metabolically labeled transcripts in single cells reveals mRNA turnover strategies. Science 2020;367:1151-1156."),
    ("qiu2022mapping", "Qiu X, Zhang Y, Martin-Rufino JD, et al. Mapping transcriptomic vector fields of single cells. Cell 2022;185:690-711."),
]


# DOIs for references the Crossref bibliographic search does not match (odd title tokens, transliterated umlauts).
DOIS = {"gerstung2020evolutionary": "10.1038/s41586-019-1907-7",
        "vogt1929gestaltungsanalyse": "10.1007/BF02109667",
        "stahl2016visualization": "10.1126/science.aaf2403",   # Crossref ranks a Faculty Opinions record first
        "gaiti2019epigenetic": "10.1038/s41586-019-1198-z",
        "scherer2025clonal": "10.1038/s41586-025-09041-8",
        "luquette2022single": "10.1038/s41588-022-01180-2",
        "gowri2026learning": "10.48550/arXiv.2610.40447",
        "lamanno2018rna": "10.1038/s41586-018-0414-6",
        "battich2020sequencing": "10.1126/science.aax3072",
        "qiu2022mapping": "10.1016/j.cell.2021.12.045"}

# arXiv metadata (DataCite) carries fields the thesis style does not use.
DROP_FIELDS = DROP_FIELDS | {"keywords", "copyright"}

# Field values to override where the registered metadata is wrong (Crossref lower-cases some German titles).
FIXES = {
    "spemann1924induktion": {
        "title": r'\"Uber Induktion von Embryonalanlagen durch Implantation artfremder Organisatoren'},
    "vogt1929gestaltungsanalyse": {
        "title": r'Gestaltungsanalyse am Amphibienkeim mit \"ortlicher Vitalf\"arbung. II. Teil: '
                 r'Gastrulation und Mesodermbildung bei Urodelen und Anuren'},
}


def words(text):
    return {w for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 3}


def crossref_match(text, cache):
    """Bibliographic search -> DOI of the best title match, or None."""
    if text not in cache:
        url = "https://api.crossref.org/works?rows=5&select=DOI,title,issued&query.bibliographic=" + urllib.parse.quote(text)
        for _ in range(3):
            r = subprocess.run(["curl", "-sL", "-m", "30", url], capture_output=True, text=True)
            try:
                cache[text] = json.loads(r.stdout)["message"]["items"]
                break
            except (json.JSONDecodeError, KeyError):
                time.sleep(3)
        else:
            cache[text] = []
        CROSSREF_CACHE.write_text(json.dumps(cache, indent=1, ensure_ascii=False))
        time.sleep(0.3)
    year = re.findall(r"\b(1[89]\d\d|20\d\d)\b", text)
    ref_words = words(text)
    best = (0, None)
    for item in cache[text]:
        tw = words(" ".join(item.get("title") or []))
        if not tw:
            continue
        overlap = len(tw & ref_words) / len(tw)
        issued = (item.get("issued", {}).get("date-parts") or [[None]])[0][0]
        if year and issued and abs(int(year[-1]) - int(issued)) > 1:
            continue
        if overlap > best[0]:
            best = (overlap, item["DOI"])
    return best[1] if best[0] >= 0.8 else None


def fetch(doi, cache):
    if doi not in cache:
        for _ in range(3):
            r = subprocess.run(["curl", "-sL", "-m", "30", "-H", "Accept: application/x-bibtex", f"https://doi.org/{doi}"],
                               capture_output=True, text=True)
            if r.stdout.strip().startswith("@"):
                cache[doi] = r.stdout.strip()
                break
            time.sleep(3)
        else:
            cache[doi] = None
        CACHE.write_text(json.dumps(cache, indent=1, ensure_ascii=False))
        time.sleep(0.3)
    return cache[doi]


def existing():
    """(DOI -> key, key -> file) across the chapter .bib files, so Chapter 1 reuses their entries."""
    by_doi, by_key = {}, {}
    for bib in sorted(BIB.glob("*.bib")):
        if bib.name == "intro.bib":
            continue
        for m in re.finditer(r"@\w+\{([^,]+),(.*?)\n\}", bib.read_text(encoding="utf-8"), re.S):
            by_key[m.group(1)] = bib.name
            d = re.search(r"\bdoi\s*=\s*\{([^}]*)\}", m.group(2), re.I)
            if d:
                by_doi[d.group(1).replace("\\_", "_").lower()] = m.group(1)
    return by_doi, by_key


def entry_for(key, text, doi, raw):
    """BibTeX entry string for one reference (plain-text @misc if the DOI or metadata could not be resolved)."""
    if not raw:
        return f"@misc{{{key},\n  note={{{latexify(text)}}}\n}}\n"
    etype, fields = parse_bibtex(raw)
    fields = {k: latexify(v) for k, v in fields.items() if k not in DROP_FIELDS}
    if "author" in fields:
        fields["author"] = ascii_names(fields["author"])
    fields["doi"] = fields.pop("DOI", doi)
    if "title" in fields:
        fields["title"] = "{" + fields["title"] + "}"
    if etype in ("inbook", "incollection"):
        etype = "incollection"
        if "journal" in fields:
            fields["booktitle"] = fields.pop("journal")
    if etype not in ("article", "book", "inproceedings", "incollection", "misc"):
        etype = "misc"
    if etype == "article" and "journal" not in fields:
        etype = "misc"
    if etype == "misc" and "journal" not in fields and "booktitle" not in fields:
        fields["howpublished"] = next((v for k, v in PREPRINT_SERVERS.items() if doi.startswith(k)), "Preprint")
    fields.update({k: "{" + v + "}" if k == "title" else v for k, v in FIXES.get(key, {}).items()})
    body = ",\n".join(f"  {k}={{{v}}}" for k, v in fields.items())
    return f"@{etype}{{{key},\n{body}\n}}\n"


def main(check_only=False):
    doi_cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    cr_cache = json.loads(CROSSREF_CACHE.read_text()) if CROSSREF_CACHE.exists() else {}
    by_doi, by_key = existing()
    entries, problems, reused = [], [], []
    seen = set()
    for key, text in REFS:
        if key in by_key:
            problems.append(f"{key}: key already used in {by_key[key]}")
            continue
        if key in seen:
            problems.append(f"{key}: duplicate key in REFS")
            continue
        seen.add(key)
        if text.lstrip().startswith("@"):  # pre-DOI classic, given verbatim
            entries.append(text.strip() + "\n")
            continue
        doi = DOIS.get(key) or crossref_match(text, cr_cache)
        print("DOI    ", key, "->", doi)
        if doi and doi.lower() in by_doi:
            reused.append(f"{key} -> cite {by_doi[doi.lower()]} (already in the chapter .bib files)")
            continue
        raw = fetch(doi, doi_cache) if doi else None
        if not raw:
            problems.append(f"{key}: no {'BibTeX' if doi else 'DOI'} found -- {text[:70]}")
        entries.append(entry_for(key, text, doi, raw))
    for line in reused:
        print("REUSE  ", line)
    for line in problems:
        print("CHECK  ", line)
    print(f"{len(entries)} entries, {len(reused)} reused, {len(problems)} to check")
    if not check_only:
        (BIB / "intro.bib").write_text("% GENERATED by scripts/build_intro_bib.py -- edit REFS in the script, not here\n\n"
                                       + "\n".join(entries), encoding="utf-8")


if __name__ == "__main__":
    main("--check" in sys.argv)
