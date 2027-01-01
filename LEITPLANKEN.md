# Leitplanken

**Zweck:** öffentliche Website, Datenschutzseiten, Update-Feed und
Release-Bilder für Syllivra (`enrzh/sAiity`). Der App-Quellcode liegt woanders.
GitHub Pages liefert den Root von `main` aus: Alles hier ist öffentlich, ein
Push auf `main` ist ein Deploy.

| Pfad | Inhalt |
| --- | --- |
| `index.html`, `site.css` | Startseite (Englisch) und ihr Stil |
| `privacy.html`, `en/privacy.html` | Datenschutz DE und EN, immer gemeinsam ändern |
| `appcast.xml` | signierter Sparkle-Feed, nur mit einem Release ändern |
| `screenshots/` | echte App-Bilder, Herkunft in `screenshots/README.md` |
| `tests/static.py`, `scripts/verify.sh` | Prüfung |

**Kontakt:** öffentlich nur `support@aiity.de`. Die persönliche
`enrico`-Adresse derselben Domain darf nirgends stehen, auch nicht in
Kommentaren, Tests, Doku oder verschleiert. Sie ist hier deshalb nur
umschrieben; die Prüfung kennt keine Ausnahmen.

**Prüfen:** `./scripts/verify.sh` vor jedem Commit. Nur Exit-Code 0 zählt.
Braucht nur Python 3. `test_site.py` (Layout im Browser) läuft getrennt und
braucht Playwright und Chromium; dafür nichts ungefragt installieren.

**Tabus**

- Kein Push, Merge oder Deploy ohne ausdrücklichen Auftrag.
- Kein `|| true` und keine abgeschwächte Prüfung, um grün zu werden.
- Kein `rm -rf`; eigene Reste mit `/usr/bin/trash` entfernen.
- Keine Tracker, externen Schriften oder Skripte, kein Build-Schritt.
