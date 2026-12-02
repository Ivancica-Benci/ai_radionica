# AI asistent za zaprimanje vozila i evidenciju radova u automehaničarskoj radionici

Završni projekt, AI centar Lipik.

## Problem
U radionici se podaci o vozilu, kilometri i obavljeni radovi prepisuju ručno, pa dolazi do
krivo upisanih kilometara, izgubljenih informacija i čestih pitanja "što je točno rađeno na kojem autu".

## Cilj
Sustav koji iz fotografija (prometna dozvola, VIN, kilometar-sat) popunjava podatke o vozilu
i nalogu, uz potvrdu čovjeka, te čuva povijest radova, dijelova i slika po vozilu.

## AI moduli i vrednovanje
| Modul | Pristupi koji se uspoređuju | Metrika |
|---|---|---|
| Prometna dozvola → polja (D.1, D.3, E, B, P.1, P.2, P.3, (14)) | A: OCR cijele slike + pravila; B: OCR + oznake polja + geometrija tablice + automatska rotacija | točnost po polju |
| Kilometri → broj | A: OCR cijele slike; B: izrezivanje regija + pravila + glasanje varijanti | točnost (točan broj) |
| VIN s vozila → nalog | OCR + uparivanje s VIN-ovima današnjih termina | točno / krivo upareno / neupareno |
| (neobavezno) Opis radova → kategorije | pravila / TF-IDF / embeddingi | F1 po klasi |

Sigurnosne mjere: čovjek uvijek potvrđuje pročitano; kilometri se provjeravaju prema povijesti vozila;
VIN se uparuje samo s današnjim terminima i odbija kad sličnost nije dovoljna.

## Podaci
Svi podaci su vlastiti, iz stvarnog poslovanja radionice u kojoj radim, i zato nisu javno dostupni (osobni i poslovno osjetljivi podaci).
U repozitoriju je samo anonimizirana tablica računa `data/anon/racuni_anon.csv` (4417 računa).
- Izlazni e-računi radionice: 4469 računa od prosinca 2021. do studenog 2026., od toga **4417 valjanih** (52 storna ili nulta).
  Po godini: 2021. 46, 2022. 679, 2023. 905, 2024. 995, 2025. 990, 2026. 802 (`results/pokrivenost_po_godini.csv`).
- Izvoz iz programa za račune (5276 računa, 2021.-2026.) služi samo za povezivanje stranke i vozila, ne za učenje.
- Fotografije dozvola (samo strana s podacima o vozilu), VIN pločica i kilometar-sata: vlastite, NISU u repozitoriju.
- Izlazni e-računi (UBL XML) i radni nalozi (CSV): poslovno osjetljivi, NISU u repozitoriju.
- Točne vrijednosti: `data/ground_truth/`.

## Pokretanje
```
python -m venv venv
venv\Scripts\activate          
pip install -r requirements.txt
# testovi (svih 7 mora ispisati OK)
python tests/test_db.py ; python tests/test_izvuci_polja.py ; python tests/test_km_pravila.py ; python tests/test_nove_funkcije.py
python tests/test_predvidi.py ; python tests/test_uvoz_kontakata.py ; python tests/test_uvoz_povijesti.py
python src/run_extraction.py --method A      # dozvole
python src/evaluate_registration.py results/predikcije_A.csv
python src/run_extraction.py --method B
python src/evaluate_registration.py results/predikcije_B.csv
python src/run_km.py                         # kilometri
python src/run_vin.py                        # VIN
# e-računi: jedna mapa po godini, sve odjednom
python src/gradi_sifrarnik.py <mapa_2021> <mapa_2022> ... <mapa_2026>
python src/priprema_racuna.py <mapa_2021> <mapa_2022> ... <mapa_2026>
python src/ml_racuni.py                      # učenje i usporedba (nekoliko minuta)
python src/uvezi_povijest.py                 # povijest vozila u bazu
python src/demo_popis.py                     # popis stranaka s telefonom za demonstraciju (ostaje lokalno)
streamlit run app/streamlit_app.py --server.address 0.0.0.0 - interno, dostupno samo djelatnicima radionice
```
OCR motor: EasyOCR (preporučeno). Ako nije instaliran, koristi se Tesseract (`OCR_BACKEND=tesseract`).

## Šifrarnik iz stvarnih računa
`python src/gradi_sifrarnik.py <mapa1> <mapa2> ...` iz izlaznih e-računa svih godina gradi (u `config/`):
`sifrarnik_radova.csv` (sustavi i vrste radova, broj računa, medijan naplaćenih sati), `sifrarnik_dijelova.csv`
(grupe dijelova s primjerima naziva), `rad_dijelovi.csv` (koji se dijelovi najčešće javljaju uz koji rad),
`ulja_motora.csv`, `proizvodjaci.csv`, `paketi.csv` (prijedlog paketa "mali/veliki servis"). Povijest po računu
(registracija, VIN, km) ide u `data/raw/` i NE objavljuje se. Pravila su ključne riječi, pa ih pregledaj i ispravi.

Rezultat nad 4417 računa: **63 vrste radova u 13 sustava, 46 grupa dijelova, 302 para rad → dio**. Barem jedan rad je
prepoznat na 92 % računa (2022.: 78 %, 2025.-2026.: 97-98 %). Najčešći radovi: servis 49 %, zamjena ulja i filtera 20 %,
dijagnostika 10 %, filter kabine 9,5 %, kontrola kočnica 8 %. Medijan naplaćenih sati kad je rad jedini na računu:
zamjena razvoda 4,4 h, veliki servis 4,5 h, antifriz 3,0 h, kočnice 1,5 h. Opis "izmjena" (starije godine) prepoznaje se
kao "zamjena".

## Spajanje postojećih podataka (kontakti, vozila, stari računi)
`python src/uvezi_kontakte_vozila.py "<mapa s izvozima>"` u bazu aplikacije upisuje vozila iz izvoza programa,
povijest radova iz e-računa i stranke iz popisa računa (kupac, telefon, OIB, e-mail), a vozilo povezuje s kupcem
preko registracije ("Mj. troš."). Dodatno čita godišnje izvoze računa (račun = broj + datum), popis klijenata (ime, adresa, OIB,
registracija), mjesta troška (registracije) i CSV otpremnice dobavljača (samo šifra i naziv dijela).
Iznosi se ne uvoze. Uvoz je ponovljiv. Baza ostaje lokalno i NE objavljuje se.
Pri upisu novog termina aplikacija prikazuje obrazac "Podaci koje imamo" (vlasnik, telefon, e-mail, OIB, adresa, vozilo,
zadnji posjet) i dopušta dopunu podataka koji nedostaju.

## Strojno učenje nad računima (anonimizirano)
`python src/priprema_racuna.py <mapa1> <mapa2> ...` (isti račun, broj + datum, uzima se jednom) pravi `data/anon/racuni_anon.csv` (na GitHub: bez registracije, VIN-a, teksta, kupaca i iznosa; vozilo je pseudonim, mjesec umjesto datuma, km u tisućama) i `data/raw/povijest_iz_racuna.csv` (osobno, samo za uvoz u bazu: `python src/uvezi_povijest.py`).
`python src/ml_racuni.py` uči i vrednuje. Vremenska podjela: **trening do kolovoza 2026. (4181 račun od 2021.), test
rujan-studeni 2026. (236 računa)**, prag i model za sate biraju se na validaciji (srpanj-kolovoz 2026.):
- **A.** dijelovi iz konteksta vozila (marka, km, mjesec) | 
- **B.** dijelovi iz planiranih radova + vozila | 
- **C.** naplaćeni sati
- usporedba: najčešće grupe (isto za sve), pravilo "rad → dijelovi", logistička regresija, random forest
- metrike: precision/recall@k, MAP, micro/macro F1, AUC po grupi dijelova; MAE za sate
- usporedba količine podataka na istom testu: samo 2026. / sve godine s istim ciljem / sve godine sa svim grupama
  (`results/ml_usporedba_kolicine.csv`)

## Rezultati
**Prijedlog dijelova i sati (isti test: 236 računa, rujan-studeni 2026.).**

| Trening | Računa | Grupa dijelova | MAP najčešće | MAP pravilo | MAP logistička | MAP random forest | MAE sati |
|---|---|---|---|---|---|---|---|
| samo 2026. (prije) | 566 | 14 | 0,770 | 0,800 | 0,805 | **0,830** | 1,35 h (GB) |
| 2021.-2026., isti cilj | 4181 | 14 | 0,755 | 0,769 | **0,829** | 0,799 | 1,39 h (GB) |
| 2021.-2026., u aplikaciji | 4181 | 44 | 0,565 | 0,686 | **0,694** | 0,683 | **1,24 h (RF)** |

Model sati u stupcu je onaj koji je izabran na validaciji. Medijan sati (bez modela): 1,44 h. Tumačenje:
- Za 14 čestih grupa (filteri, ulje, antifriz) stari računi ne podižu MAP: 0,829 naspram 0,830. Česti servisni dijelovi
  su se dobro naučili već iz 2026.
- Stari računi omogućuju **44 grupe umjesto 14**, uključujući rijetke popravke: set razvoda AUC 0,88, natezač i valjčići 0,88,
  višekanalni remen 0,83, krajnici i spone 0,77 (česte: filter ulja 0,80, filter kabine 0,77, ulje 0,77). MAP je niži jer je
  zadatak teži (44 grupe), ali je prijedlog u aplikaciji potpuniji.
- **Sati: MAE 1,24 h** (random forest, R² 0,10), prije 1,35 h, medijan 1,44 h. Bolje za oko 8 % zahvaljujući većem uzorku.
- Sama marka i kilometri ne pomažu (bez planiranih radova RF 0,730 < najčešće 0,755); planirani radovi da.
- Potrošni materijal se ne može predvidjeti (AUC 0,42) jer se upisuje nedosljedno.

**OCR (vlastite fotografije, ručno upisane točne vrijednosti; duplikati izostavljeni sa `src/pripremi_oznake.py`).**
Prometne dozvole, 37 označenih slika, udio potpuno točno pročitanih vrijednosti po polju:

| Polje | A: cijela slika + pravila | B: oznake polja + geometrija |
|---|---|---|
| Snaga kW (P.2) | 0 % | **88 %** |
| Gorivo (P.3) | 67 % | **70 %** |
| Obujam cm³ (P.1) | 0 % | **54 %** |
| Datum prve registracije (B) | 29 % | **47 %** |
| Model (D.3) | 0 % | **45 %** |
| Marka (D.1) | **64 %** | 33 % |
| VIN (E) | 8 % | 5 % |
| Tip (14) | 0 % | 0 % |

Pristup B je bolji na 5 od 8 polja jer koristi strukturu dokumenta; A je bolji za marku jer traži poznate nazive.
VIN pročitan znak po znak rijetko je potpuno točan (jedan krivi znak od 17 = greška), a tip (14) nije pročitan nijednom.

Kilometar-sat (24 slike): A 54 %, B 54 % točnih brojeva.
VIN s vozila (17 slika), uparivanje s VIN-ovima zakazanih vozila: **82 % točno, 0 % krivo upareno** (ostalo neupareno, unos ručno).
Zaključak: sirovo čitanje VIN-a je slabo, ali uparivanje s terminima daje upotrebljiv i siguran rezultat (nijedno vozilo nije
zamijenjeno drugim). Zato aplikacija uvijek traži potvrdu čovjeka. Detalji po slici: `results/` (ne objavljuju se jer sadrže VIN-ove).

## Ograničenja
- Oznake radova i dijelova dolaze iz ključnih riječi u tekstu, ne od čovjeka ni iz šifara dijelova.
- Starije godine imaju manje podataka u tekstu: dio prepoznat na 4 % računa 2021., 35 % 2022., 64-70 % od 2023.;
  kilometri u opisu samo 7-15 % računa 2023.-2025.
- Opisi radova od rujna 2026. znatno su kraći ("servis vozila na ... km"), pa je test stroži od treninga.
- Naplaćeni sati su procjena vlasnika, ne izmjereno trajanje.
- OCR: segmentni LCD zaslon, odsjaj, utisnute pločice, različiti izgled dozvola, mali broj slika (37 / 24 / 17).

## Budući rad
Klasifikacija opisa radova (TF-IDF, zatim embeddingi) umjesto pravila s ključnim riječima; vision LLM za dozvolu samo uz
lokalni model ili anonimizaciju; više slika kilometar-sata (LCD); kartica servisa (PDF), uvoz PDF otpremnica, narudžba dijelova,
obavijesti stranci, izvještaji o zaradi.
