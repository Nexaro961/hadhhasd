# Discord Bot - Ticket Support System

## Projekt-Übersicht
Ein Discord Bot mit vollständigem Ticket-Support-System für Hamburg Ticket Support.

## Features
- **Always Online**: Bot bleibt immer online und zeigt seinen Status
- **/ticket-embed create**: Command zum Erstellen des Ticket-Embeds
- **Dropdown Menu**: 4 Kategorien (Allgemeiner Support, Partnerschaft, Team Anliegen, Content Creator)
- **Private Tickets**: Automatische Kanal-Erstellung mit Berechtigungen
- **Close Ticket Button**: Ticket-Schließ-Button in jedem Kanal

## Architektur
- `bot.py`: Hauptdatei mit allen Commands und Event-Handlern
- `requirements.txt`: Dependencies (discord.py, python-dotenv)

## Verwendete Libraries
- discord.py 2.3.2: Discord Bot Framework
- python-dotenv 1.0.0: Umgebungsvariablen

## Secrets
- DISCORD_TOKEN: Discord Bot Token (gespeichert als Secret)

## Nächste Schritte
- Bot läuft im Workflow
- Command `/ticket-embed create` in Discord verwenden
- Anpassungen bei Bedarf
