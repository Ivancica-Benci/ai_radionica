"""Uvoz izlaznih e-računa (UBL XML, HR CIUS) u tablicu (CSV).

Iz računa se uzimaju samo poslovni podaci (rad, sati, dijelovi, iznosi, način plaćanja,
registracija). Podaci o kupcu (ime, OIB, adresa) se NAMJERNO NE čitaju.

  python src/import_racuni.py <mapa_s_xml> results/racuni.csv
"""
import csv
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

NS = {"cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
      "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"}
REG_RE = re.compile(r"\b([A-ZŠĐČĆŽ]{2})\s?-?\s?(\d{3,4})\s?-?\s?([A-Z]{1,2})\b")
# Šifre načina plaćanja prema UN/CEFACT 4461; provjeri odgovara li to vašem programu.
NACIN = {"10": "gotovina", "30": "transakcijski", "31": "transakcijski",
         "42": "transakcijski", "48": "kartica", "54": "kartica"}
STUPCI = ["datoteka", "broj_racuna", "datum", "broj_ponude", "registracija", "registracija_nesklad",
          "model_tekst", "sati", "cijena_sata", "opis_rada", "opis_dijelova", "iznos_dijelova_neto",
          "ukupno_neto", "ukupno_s_pdv", "nacin_placanja_sifra", "nacin_placanja", "ima_pdf"]


def _t(e, putanja):
    x = e.find(putanja, NS)
    return x.text.strip() if x is not None and x.text else ""


def _reg(tekst: str) -> str:
    m = REG_RE.search((tekst or "").upper())
    return f"{m[1]}{m[2]}{m[3]}" if m else ""


def _plosno(tekst: str) -> str:
    return " / ".join(r.strip() for r in (tekst or "").splitlines() if r.strip())


def parsiraj(putanja) -> dict:
    r = ET.parse(putanja).getroot()
    linije = r.findall("cac:InvoiceLine", NS)
    rad, dijelovi = [], []
    for l in linije:
        naziv = _t(l, "cac:Item/cbc:Name")
        (dijelovi if naziv.upper().startswith("UGR") else rad).append((l, naziv))

    izvori = [_reg(_t(r, "cbc:AccountingCost"))]
    for l, naziv in rad + dijelovi:
        izvori += [_reg(_t(l, "cac:Item/cac:SellersItemIdentification/cbc:ID")), _reg(naziv)]
    razlicite = {x for x in izvori if x}
    acc = _t(r, "cbc:AccountingCost")
    sifra = _t(r, "cac:PaymentMeans/cbc:PaymentMeansCode")
    sati = sum(float(_t(l, "cbc:InvoicedQuantity") or 0) for l, _ in rad)
    cijene = [float(_t(l, "cac:Price/cbc:PriceAmount") or 0) for l, _ in rad]
    return {
        "datoteka": Path(putanja).name,
        "broj_racuna": _t(r, "cbc:ID"),
        "datum": _t(r, "cbc:IssueDate"),
        "broj_ponude": _t(r, "cac:OrderReference/cbc:ID"),
        "registracija": next((x for x in izvori if x), ""),
        "registracija_nesklad": len(razlicite) > 1,
        "model_tekst": acc.split(" - ", 1)[1] if " - " in acc else "",
        "sati": sati,
        "cijena_sata": cijene[0] if cijene else "",
        "opis_rada": " | ".join(_plosno(n) for _, n in rad),
        "opis_dijelova": " | ".join(_plosno(n) for _, n in dijelovi),
        "iznos_dijelova_neto": round(sum(float(_t(l, "cbc:LineExtensionAmount") or 0) for l, _ in dijelovi), 2),
        "ukupno_neto": _t(r, "cac:LegalMonetaryTotal/cbc:TaxExclusiveAmount"),
        "ukupno_s_pdv": _t(r, "cac:LegalMonetaryTotal/cbc:PayableAmount"),
        "nacin_placanja_sifra": sifra,
        "nacin_placanja": NACIN.get(sifra, "nepoznato"),
        "ima_pdf": bool(r.findall("cac:AdditionalDocumentReference/cac:Attachment", NS)),
    }


def main(mapa, izlaz):
    redovi = [parsiraj(p) for p in sorted(Path(mapa).glob("*.xml"))]
    Path(izlaz).parent.mkdir(parents=True, exist_ok=True)
    with open(izlaz, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=STUPCI, delimiter=";")
        w.writeheader()
        w.writerows(redovi)
    print(f"Uvezeno računa: {len(redovi)} -> {izlaz}")
    return redovi


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
