<div align="center">

# Solarpegel

**Frag dein Balkonkraftwerk, was es gerade tut.**<br>
Ein kleiner lokaler MCP-Server für die Solakon ONE. Dein KI-Assistent liest das Gerät im Heimnetz und sagt,
was los ist. Ohne Konto, ohne Cloud von uns, nur lesend.

[Schnellstart](#schnellstart) · [Was du fragen kannst](#was-du-fragen-kannst) · [Register](docs/registers.md) ·
[English](README.md)

</div>

> *„Warum kommt gerade nichts raus?“*
>
> Es wird nichts abgegeben. Der Speicher steht bei 19 %, die eingestellte Untergrenze ist 20 %.

So antwortet das Werkzeug `explain_state`. Jede Erklärung sagt dazu, ob sie direkt aus den Messwerten folgt
(`measured`) oder eine Schlussfolgerung ist (`likely`).

## Schnellstart

Nötig sind Python ab 3.11 auf einem Rechner im selben Netz und die Adresse der ONE (steht im Router). Dort am besten
eine feste Adresse vergeben.

```bash
git clone https://github.com/solarpegel/solarpegel && cd solarpegel
python3 -m venv .venv && .venv/bin/pip install .
.venv/bin/solarpegel --ip 192.168.1.50
```

Beim ersten Start erscheint ein fertiger Befehl `claude mcp add …` mit deinem Zugangstoken. Dort ausführen, wo Claude
Code läuft, und fragen: *„Was macht mein Balkonkraftwerk gerade?“*

**Docker**, zum Beispiel auf einem NAS:

```bash
SOLARPEGEL_IP=192.168.1.50 docker compose -f compose.example.yml up -d
docker compose -f compose.example.yml logs     # zeigt den Befehl einmal
```

Alle Optionen: `solarpegel --help`. Ausprobieren ohne Gerät: siehe [README.md](README.md#quick-start).

## Was du fragen kannst

- *„Warum kommt nichts raus, obwohl die Sonne scheint?“*
- *„Wie viel hat die Anlage diese Woche erzeugt?“*
- *„Hat sie nachts aus dem Netz nachgeladen?“*
- *„Ist etwas ausgefallen, während ich weg war?“*

## Gut zu wissen

- **Frühe Version.** Getestet mit dem Simulator aus diesem Repository und einige Minuten an einer echten ONE.
  Rückmeldungen sind willkommen.
- **Nur lesend.** Hier gibt es keinen Code, der in die ONE schreibt.
- **Nur veröffentlichte Register.** Verwendet werden Register, die die
  [offizielle Home-Assistant-Integration](https://github.com/solakon-de/solakon-one-homeassistant) veröffentlicht.
  Netzbezug und Einspeisung des ganzen Hauses in kWh fehlen deshalb. Wer Home Assistant nutzt und Werte und Schalter
  möchte, nimmt am besten diese Integration.
- **Der Verlauf beginnt mit dem ersten Start.** Eine Zeile je Minute in SQLite. Gelöscht wird nichts.
- **Der Anbieter deines Assistenten sieht die Antworten.** Der Server selbst spricht nur mit deiner ONE.
- **Nur im Heimnetz.** Voreingestellt antwortet er nur dem eigenen Rechner. Mit `--host 0.0.0.0` auch anderen im Netz,
  dann unverschlüsselt. Nie per Portfreigabe öffnen.
- **Assistenten im Web und auf dem Handy** erreichen keinen Server im Heimnetz. Claude Code schon.

## Lizenz

[Apache-2.0](LICENSE), ausgenommen Name und Logo. Unabhängiges Projekt, nicht mit Solakon verbunden, siehe
[NOTICE](NOTICE).

Jürgen Koller Software GmbH · [Impressum](https://juergenkoller.software/impressum.html)
