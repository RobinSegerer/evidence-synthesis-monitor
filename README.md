# Evidence Synthesis Monitor (ESM)

Streamlit-App für fachübergreifendes Hochschulbenchmarking. Keine Verbindung zu FLAPS oder Verbesserungswürfel. SQLite ist die Standardeinstellung; ein separates Supabase/PostgreSQL-Projekt kann optional als persistenter Speicher verwendet werden. Die App läuft lokal oder auf Streamlit Community Cloud. Im Hostingbetrieb wird für reale Daten eine getrennte persistente Datenbank empfohlen.

## 1. Installation (macOS/Linux)

Python 3.11 oder 3.12 empfohlen. ZIP entpacken, Terminal im Ordner `esm_project` öffnen:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
streamlit run app.py
```

Windows: Aktivierung `.venv\Scripts\activate`, statt `cp` den Explorer oder `copy .env.example .env` nutzen. Die Demo startet mit künstlichen Daten; zum Anzeigen realer Daten Demo in der Seitenleiste deaktivieren. Standardmässig nur lokal verwenden (bei Bedarf `streamlit run app.py --server.address localhost`).

## 2. OpenAlex-Abruf

Neuen API-Key unter https://openalex.org/settings/api erstellen (früher im Notebook exponierten Key widerrufen). In `.env` als `OPENALEX_API_KEY` eintragen. Niemals die `.env` teilen. Im zweiten Terminal dieselbe virtuelle Umgebung aktivieren.

```bash
python collect.py --list-fields
# Kurzer technischer Pilot, keine repräsentative Stichprobe:
python collect.py --field 32 --start 2024 --end 2025 --pilot 3 --max-requests 200
# Regionale Analysen (gleiche Einstellungen für beide Fächer):
python collect.py --field 32 --start 2015 --end 2025 --max-requests 1000
python collect.py --field 27 --start 2015 --end 2025 --max-requests 1000
```

32 = Psychology, 27 = Medicine. `--list-fields` liefert alle OpenAlex Fields, auch für weitere Fachreferate. Standardländer AT BE CH CZ DE FR HU IE LI LU MC NL PL SK SI GB; anpassbar mit `--countries CH DE AT` etc. `--language all` erlaubt eine explorative mehrsprachige Analyse; Erkennung für nicht-englische Titel ist lückenhaft. Standard ist Englisch in Zähler und Nenner. `--min-all-works 5000` ist ein institutionsweiter historischer Vorfilter, keine fachbezogene Schwelle. Die fachbezogene Mindestzahl wird erst bei Analyse in der App festgelegt. `--include I... --exclude I...` für manuell geprüfte Institutionen.

Jede vollständig abgerufene Institution-Jahr-Zelle wird atomar gespeichert. Erneuter Aufruf mit denselben Parametern setzt fort, auch `python collect.py --resume DATENSATZID --max-requests 1000`. Unterbrochene Zelle wird neu abgefragt. Request-Limit begrenzt die Zahl der Requests, **nicht** das Geldbudget; OpenAlex-Tarif prüfen. Der Abruf ist bewusst konservativ: institutionenweise Nenner statt unkontrollierter Gruppenabfragen; für grosse Medizin-Stichproben können viele tausend Requests erforderlich sein. Backoff bei 429/5xx. Die API kann sich ändern; Pilot zuerst ausführen. Parallelabrufe derselben Konfiguration vermeiden.

`--snapshot v2` erstellt einen neuen, getrennten Datensatz für eine Wiederholung. Neue Jahresbereiche werden derzeit neu erhoben; kein automatischer inkrementeller Abgleich über Datensatzgrenzen. Kein alter CSV-Checkpoint wird ungeprüft übernommen. Analyse und Titel-Reklassifikation benötigen keine API, sofern die Titel in der Kandidatenmenge sind; bei Sucherweiterungen neu erheben. Konfiguration und Kandidaten werden gespeichert, nicht sämtliche Publikationstitel.

### Universitätskliniken

Direkte OpenAlex-Institutionen sind Standard. Klinikzuordnung manuell kontrollieren und z.B. `affiliations.json` als `{ "I123": ["I456", "I789"] }` anlegen (Beispiel-IDs, ersetzen). `--affiliations affiliations.json` gruppiert die Klinik-Affiliations mit der Hochschule in derselben OR-Abfrage; innerhalb einer Universität zählt jeder Work einmal. Keine automatische Klinik-Zuordnung; Konsistenz zwischen Feldern prüfen. `type:education` ist breiter als Universität, Stichprobe fachlich prüfen.

## 3. Optional: separates Supabase-Projekt

Neues Projekt `Evidence Synthesis Monitor` anlegen; nicht FLAPS oder Verbesserungswürfel verwenden. Unter Connect den Session-Pooler-Verbindungsstring kopieren (IPv4-tauglich), Passwort lokal einsetzen bzw. URL-kodieren. In `.env` `ESM_DATABASE_URL=postgresql://...` setzen. `pip install -r requirements-supabase.txt`. Die App/CLI erzeugt bei der ersten Verbindung die Tabellen im privaten Schema `esm_private`, ohne Data-API-Exposition. Zugriff ausschliesslich aus lokalem Python über die Datenbankverbindung; kein DB-Passwort oder Service-Key im Browser oder Repository. Das Schema nicht zu den exponierten Schemas hinzufügen. SSL wird verlangt; für Produktionsbetrieb Zertifikatsprüfung und einen dedizierten eingeschränkten DB-User einrichten. Keine bestehende Datenbank automatisch geändert. SQLite- und PostgreSQL-Datenbestände sind getrennt; Migration existierender Daten ist nicht implementiert.

## 4. Was wird gemessen?

* Journalpublikationen (`article|review`) mit primärem OpenAlex Topic im gewählten Field. Full Counting pro Institution, nicht Anzahl weltweit eindeutiger Publikationen. Klinische Psychologie, Psychiatrie und Neurowissenschaften können in anderen Fields liegen.
* Titelbasierte, mehrlabelige Erkennung; Suchbegriffe aus der Taxonomie, zusätzliche breite Kandidatenbegriffe und anschliessende Regex. Legacy `title.search`-Filter (in der aktuellen API-Dokumentation als deprecated, aber weiterhin unterstützt beschrieben) mit OR-Gruppen; Pilot muss das Verhalten bestätigen. Protokollausschluss heuristisch. Kein Beleg methodischer Qualität; Recall und Precision nicht empirisch validiert. Netzwerkmeta-Analysen zählen auch als MA. Andere Untertypen sind in der Taxonomie enthalten, aber nicht alle separat im Dashboard dargestellt.
* Vier disjunkte Kategorien innerhalb erkannter Synthesen: SR-only, MA-only, beide Labels, andere. SR und MA als Gesamtkategorien überlappen. Eine MA ohne SR-Label ist nicht notwendigerweise unsystematisch; ein SR ohne MA-Label ist nicht notwendigerweise ohne quantitative Synthese.
* D = 100(MA−SR)/N in Prozentpunkten; beide Labels heben sich in der Differenz auf. MA/SR und P(SR-Label | MA-Label), P(MA-Label | SR-Label), Jaccard-Overlap und gerichtete Diskordanz werden ausgegeben; Nenner null = NA. Wilson-Intervall für Titelindikator.
* Feld-/Jahresnormalisierung: für jedes Subfield × Jahr gepoolte Referenzrate p; E_i = Summe N_ift p_ft. O/E je Kategorie, O/E(MA)−O/E(SR), sowie die beobachtete minus erwartete MA−SR-Differenz in Prozentpunkten. Referenz enthält die Zielinstitution und zählt institutionelle Zuordnungen mehrfach. Nicht mit einem unabhängigen Signifikanztest verwechseln. Länderfilter ändert die Referenz nicht.
* MLE NB2, log(E[Y])=β0+β1 log(N); Mid-Quantil-Residuen; KI des Mittelwertes, bedingte Vorhersageintervalle; Test β1=1. Keine Pseudocounts. Keine Bootstrap-Intervalle, Beta-Binomial- oder Leave-one-out-Modelle in dieser Version. Schätzprobleme werden als solche angezeigt. Kooperationen und Mehrfachtests begrenzen inferenzstatistische Interpretation. NB ist nicht nach oben durch N beschränkt.
* Jahresanteile und gepoolte gleitende Drei-Jahres-Anteile. Vergleich mehrerer Fields für identisch konfigurierte Datensätze und gemeinsame Institutionen.
* Autorenschaft und OA auf Basis vorhandener Metadaten; keine gesicherte Feststellung der Federführung. OpenAlex-Autorlisten können gekürzt sein.
* Unvollständige Institutionen werden nicht als Nullwerte behandelt. Die App blockiert standardmässig unvollständige Regionen; explorativer Modus berücksichtigt nur Institutionen mit vollständigem Jahresbereich. Kandidaten und Nenner können bei Änderungen der Live-Datenbank zwischen Requests abweichen; Plausibilitätsprüfungen stoppen auffällige Zellen.

## 5. Tests und Status

`python -m unittest discover -s tests -v` prüft Taxonomie, Überlappung, Normalisierung, NB-Modell auf Demo-Daten, fehlende Zellen, SQLite-Resume und inkonsistente Subfield-Nenner. Python-Syntax geprüft. Live-API, echte Supabase-Verbindung und Streamlit-Browseransicht wurden in der Erstellungsumgebung nicht ausgeführt; deshalb Pilot vor grosser Analyse. Keine automatisierte Study-Design-/Abstract-Validierung, keine garantierte Recall-Schätzung. Für belastbare Publikation manuell stratifizierte Validierung durchführen.

Dokumentation: https://developers.openalex.org/api-reference/works ; https://developers.openalex.org/guides/searching ; https://supabase.com/docs/guides/database/connecting-to-postgres

## Online-Bereitstellung (Streamlit Community Cloud)

1. Unter https://share.streamlit.io/ mit GitHub anmelden und eine neue App anlegen.
2. Repository `RobinSegerer/evidence-synthesis-monitor`, Branch `main`, Einstiegspunkt `app.py` auswählen. Python 3.12 verwenden.
3. Deploy. Die Demo läuft ohne Zugangsdaten und enthält ausschliesslich künstliche Daten.
4. Für reale Daten später einen separaten Supabase/PostgreSQL-Datenspeicher einrichten. Die Datenbank-Verbindungs-URL (`ESM_DATABASE_URL`) nur als serverseitiges Secret hinterlegen; niemals in GitHub committen. Der OpenAlex-Abruf erfolgt separat über `collect.py` und nicht durch öffentliche Dashboard-Besucher.

Lokales SQLite ist auf Streamlit Community Cloud nicht als dauerhafter Datenspeicher geeignet. Eine öffentlich erreichbare App darf nur Daten anzeigen, die auch öffentlich zugänglich sein sollen. Die beiden bestehenden Supabase-Projekte bleiben unberührt.
