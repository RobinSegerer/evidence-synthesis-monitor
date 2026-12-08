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

Windows: Aktivierung `.venv\Scripts\activate`, statt `cp` den Explorer oder `copy .env.example .env` nutzen. Die App startet in der geschützten Datenerhebung; die Analyse zeigt ausschliesslich gespeicherte OpenAlex-Daten. Standardmässig nur lokal verwenden (bei Bedarf `streamlit run app.py --server.address localhost`).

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

Das bisherige Supabase-Projekt `RobinSegerer's Project` wurde für ESM wiederverwendet, nachdem die Cloud-Synchronisation des Verbesserungswürfels deaktiviert wurde. FLAPS bleibt unberührt. ESM nutzt ausschliesslich das separate Schema `esm_private` und die eingeschränkte Rolle `esm_app`. Unter Connect den Session-Pooler-Verbindungsstring kopieren (IPv4-tauglich), Passwort lokal einsetzen bzw. URL-kodieren. In `.env` `ESM_DATABASE_URL=postgresql://...` setzen. `pip install -r requirements-supabase.txt`. Das private Schema `esm_private` und die beiden Tabellen sind vorab eingerichtet; der Laufzeitbenutzer benötigt keine DDL-Rechte. Die Rolle `esm_app` muss durch den Projektinhaber mit einem eigenen zufälligen Passwort und LOGIN aktiviert werden. Im Supabase SQL Editor: `ALTER ROLE esm_app LOGIN PASSWORD 'EIGENES_ZUFALLSPASSWORT';` (Platzhalter lokal ersetzen, niemals in GitHub committen). Im Session-Pooler-String den Benutzernamen durch `esm_app.bhsdujmqzjbygeldncgz` ersetzen, Host und Port aus dem Connect-Dialog unverändert übernehmen. Kein Zugriff auf die bisherigen Würfel-Tabellen. Zugriff ausschliesslich aus lokalem Python über die Datenbankverbindung; kein DB-Passwort oder Service-Key im Browser oder Repository. Das Schema nicht zu den exponierten Schemas hinzufügen. SSL wird verlangt; für Produktionsbetrieb Zertifikatsprüfung und einen dedizierten eingeschränkten DB-User einrichten. Keine bestehende Datenbank automatisch geändert. SQLite- und PostgreSQL-Datenbestände sind getrennt; Migration existierender Daten ist nicht implementiert.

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
3. Deploy. Die App zeigt ohne erhobene Daten keine fiktiven Institutionen; für Datenerhebung sind Admin-Passwort und OpenAlex-Key erforderlich.
4. Für reale Daten den vorbereiteten Supabase/PostgreSQL-Datenspeicher verbinden. Die Datenbank-Verbindungs-URL (`ESM_DATABASE_URL`) nur als serverseitiges Secret hinterlegen; niemals in GitHub committen. Der OpenAlex-Abruf kann über `collect.py` oder über den geschützten Administrationsbereich erfolgen. Öffentliche Dashboard-Besucher können keine Abfragen starten.

Lokales SQLite ist auf Streamlit Community Cloud nicht als dauerhafter Datenspeicher geeignet. Eine öffentlich erreichbare App darf nur Daten anzeigen, die auch öffentlich zugänglich sein sollen. FLAPS bleibt unberührt; im bisherigen Würfelprojekt werden alte Tabellen erhalten und ESM separat gespeichert.


## Datenerhebung über die Online-App (Admin)

Im Streamlit-Dashboard die App-Einstellungen → Secrets öffnen und die folgenden Root-Level-Einträge ergänzen. Platzhalter ersetzen; keine echten Zugangsdaten ins Repository oder in den Chat kopieren:

```toml
OPENALEX_API_KEY = "DEIN_NEUER_OPENALEX_KEY"
ESM_ADMIN_PASSWORD = "DEIN_LANGES_ADMIN_PASSWORT"
# Für persistente, grössere Analysen später ergänzen:
# ESM_DATABASE_URL = "postgresql://..."
```

Ein zufälliges, einzigartiges Passwort mit mindestens 20 Zeichen verwenden; z. B. im Passwortmanager erzeugen. Der Adminbereich ist ohne ein konfiguriertes Passwort deaktiviert. Die Anmeldung gilt 30 Minuten pro Browsersitzung, Passwortänderung entzieht alten Sitzungen die Berechtigung. Die Zahl fehlerhafter Anmeldungen ist pro Serverprozess begrenzt. Für Mehrbenutzerbetrieb bzw. sensible Daten zusätzlich die Zugangsverwaltung des Hosters oder eine zentrale Authentifizierung nutzen. Der Adminschutz gilt für Abrufe, nicht für die öffentliche Analyseansicht.

1. Im Seitenmenü Datenerhebung (Admin) auswählen, anmelden.
2. Für einen ersten technischen Pilot Psychologie (32) oder Medizin (27), CH, 2024–2025, Pilot aktiv wählen. Weitere Fields können aus dem OpenAlex-Katalog geladen werden.
3. Institutionsabruf bestätigen, Datensatz vorbereiten. Konfiguration und Institutionenliste werden gespeichert.
4. Datensatz wählen, HTTP-Request- und Zeitbudget einstellen, Kostenhinweis bestätigen und Nächste Etappe abrufen. Standard: 3 Institution-Jahr-Zellen, max. 100 HTTP-Anfragen, ca. 120 Sekunden. Grössere Zellen können ein höheres Budget benötigen.
5. Bei einer erneuten Etappe werden vollständig gespeicherte Zellen übersprungen. Abgebrochene Zellen werden komplett wiederholt. Keine Hintergrundaufgabe; die Etappe läuft nur während der aktuellen Streamlit-Ausführung. Zeitbudget ist näherungsweise (Netzwerk-/Datenbanklaufzeit kann es überschreiten). Request-Limit ist kein Geldlimit; API-Budget separat im OpenAlex-Konto kontrollieren. Gemeldete API-Kosten sind nur ein Teilbetrag, falls Antworten keine Kostenmetadaten enthalten.
6. Unter Analyse den Datensatz auswählen. Der explorative Modus erlaubt unvollständige Regionen, aber nur vollständig erfasste Institutionen. Pilotdaten sind nicht repräsentativ.

Ohne ESM_DATABASE_URL ist nur ein Pilotabruf mit ausdrücklicher Bestätigung erlaubt. Die SQLite-Datei auf Community Cloud kann bei Reboot, Deployment oder Serverwechsel verloren gehen. Nicht-Pilotdatensätze setzen in der Online-Oberfläche eine konfigurierte PostgreSQL-Verbindung voraus. Für die Vollerhebung die vorbereitete Supabase-Datenbank mit der eingeschränkten Rolle verwenden. Ein bestehender SQLite-Pilot wird nicht automatisch in PostgreSQL übertragen.

Der Administrationsbereich nutzt dieselbe Datensatzkonfiguration wie die CLI. Ein Prozess-Lock verhindert parallele Abrufe in einem Streamlit-Serverprozess, nicht über mehrere Serverinstanzen oder parallel gestartete CLI-Prozesse hinweg. Kein automatischer Abruf beim Aufruf der Seite. Der öffentliche Zugriff auf das Dashboard erlaubt auch das Lesen der darin bereitgestellten bibliometrischen Metadaten; bei Bedarf die App im Hosting-Dienst privat schalten.

Der neue Admin-Code und die Integration wurden ins Repository übernommen. Browser-, Hosting- und Live-API-Tests sowie ein Test der echten PostgreSQL-Verbindung sind noch erforderlich.


## Schweizer Universitätskliniken und Fokusinstitutionen

In der Online-Datenerhebung ist die automatische Schweizer Klinikzuordnung standardmässig aktiv. Für Basel, Bern, Zürich, Lausanne und Genf werden die fünf Hauptuniversitätsspitäler mit eindeutigen, exakten Namens-/Aliasabgleichen in OpenAlex aufgelöst. Für Basel, Bern und Zürich werden zusätzlich ausgewählte Kinder-, Psychiatrie- und orthopädische Universitätskliniken gesucht. Die Auflösung erfolgt bei der Datensatzvorbereitung; ein nicht eindeutig identifiziertes Hauptspital stoppt die Erstellung, eine fehlende Spezialklinik wird im Zuordnungsbericht angezeigt. Es werden keine geschätzten OpenAlex-IDs verwendet. Die effektive Zuordnung ist in `extra_affiliations` gespeichert; manuelle Einträge können je Universität die automatische Gruppe überschreiben. Zugeordnete Klinik-IDs werden nicht als separate Vergleichseinheiten erhoben.

Zähler und Nenner verwenden dieselbe OR-Vereinigung der Affiliations-IDs. Eine Publikation mit Universität und Klinik wird innerhalb der konsolidierten Einheit nur einmal gezählt. Kooperationen zwischen verschiedenen Universitäten zählen weiterhin je Universität (Full Counting). Die Zuordnung bedeutet eine bibliometrische Konsolidierung, nicht zwingend eine rechtliche Unterstellung. Basel, Bern und Zürich werden bei Auswahl der Schweiz zusätzlich in die Institutionsliste aufgenommen und bei einem Testabruf priorisiert. Ihre Namen werden in den zentralen Vergleichsgrafiken hervorgehoben, sofern ihre Daten vollständig und oberhalb der fachbezogenen Mindestschwelle sind. Fehlende Fokusinstitutionen werden explizit angezeigt.

Ältere Datensätze werden nicht nachträglich umgerechnet. Einen neuen Datensatz mit aktivierter Klinikzuordnung vorbereiten. Die Zuordnungen sind derzeit nur für die Schweiz automatisiert; bei internationalen Vergleichen werden unterschiedliche institutionelle Abgrenzungen ausdrücklich als Limitation angezeigt. Für internationale Vergleiche entweder die ausländischen Universitätskliniken ebenfalls kuratieren (manuelle JSON-Zuordnung), oder eine konsistente Analyse ohne Klinikzuordnungen als Sensitivitätsanalyse durchführen. Die Live-Auflösung und die Browserdarstellung sind noch zu testen.


## Internationale institutionelle Abgrenzung (aktuell)

Die Online-Datenerhebung nutzt standardmässig das Universitätsverzeichnis des CWTS Leiden Ranking Open Edition 2026 (DOI 10.5281/zenodo.23598555, CC0). Dies ersetzt den früheren automatischen OpenAlex-Institutionenfilter und die ausschliesslich schweizerische Klinikzuordnung. Beim Start einer neuen Sitzung einmal "Leiden-Tabellen automatisch laden" anklicken. Der Import liest nur university und university_affiliated_organization aus dem Original-ZIP über HTTP Range; er bricht ab, wenn der Server keinen Teilabruf unterstützt oder das Lesebudget von 32 MiB überschritten wird. Alternativ die beiden entpackten Originaltabellen hochladen. Ein vollständiger Datenarchivdownload erfolgt nicht durch die App.

Zwei Modi verwenden dieselbe CWTS-Universitätsliste: (1) Leiden-Konsolidierung, die component und joint mit positivem Gewicht als zusätzliche Affiliations-IDs berücksichtigt, (2) direkte Universitätsaffiliation als Sensitivitätsanalyse. Associated wird nicht zusätzlich pauschal zugerechnet. Bei joint kann eine Einrichtung mehreren Universitäten zugeordnet sein. Full Counting zählt eine Publikation je konsolidierter Universität einmal. Dies reproduziert nicht die vollständige Leiden-Publikationsauswahl oder deren Fractional Counting; CWTS liefert hier die institutionelle Abgrenzung, ESM die eigene OpenAlex-Publikationsauswahl. Quelle, SHA-256 der beiden Tabellen, Verzeichnisversion und Zuordnung werden im Datensatz gespeichert. Vorhandene ältere Datensätze bleiben lesbar; neue Online-Abrufe mit der alten Institutionsdefinition sind gesperrt. Die fachbezogene Mindestzahl in der Analyse bleibt einstellbar. Die automatische Auflösung im Live-Betrieb muss noch mit den Originaltabellen geprüft werden. Ein ROR-Hierarchiemodus ist noch nicht implementiert.


## Vereinfachte Oberfläche (aktuell)

Die Datenerhebung ist ohne separaten Login oder Freigabeschalter nutzbar. `ESM_ADMIN_PASSWORD` und `ESM_PRIVATE_APP` werden nicht mehr benötigt. `OPENALEX_API_KEY` und `ESM_DATABASE_URL` bleiben erforderlich. Bei öffentlicher Bereitstellung können Besucher das API-Kontingent beanspruchen und Datensätze anlegen. Abrufe erfolgen ausschliesslich auf Klick und mit begrenzter Dauer, Anfragezahl und Etappengrösse.

Fachgebiet (Psychologie/Medizin), Region (Schweiz/DACH/Europa/Weltweit) und Zeitraum reichen zur Vorbereitung. Die CWTS-Tabellen werden beim ersten Bedarf automatisch geladen. Erweiterte Methoden- und Abrufoptionen sind eingeklappt. Pro Klick erfolgt eine begrenzte Etappe; die Oberfläche zeigt die aktuelle Universität, Jahr, laufende Abfragephase, Anzahl HTTP-Anfragen und gespeicherte Einheiten. Bestehende Datensätze bleiben erhalten. Eine private Plattformfreigabe ist optional.


## Fortlaufender Abruf

Die aktuelle Online-Oberfläche startet mit einem Klick einen fortlaufenden Lauf über sämtliche offenen Universität-Jahr-Einheiten. Keine 30-Einheiten-Grenze mehr. Als technische Obergrenzen gelten 8 Stunden und 50 000 HTTP-Anfragen pro Lauf; das OpenAlex-Kontingent kann früher erschöpft sein. Nach jeder vollständigen Einheit erfolgt ein Datenbank-Commit. Bei Fehler, Stopp oder Neustart erneut auf Datenerhebung fortsetzen klicken. Streamlit Community Cloud garantiert keinen unbeaufsichtigten Hintergrundbetrieb bei geschlossener Browser-Sitzung. Die App geöffnet lassen; keine automatischen Folgeabrufe nach einem Fehler oder Plattformabbruch.
