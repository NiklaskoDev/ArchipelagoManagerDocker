"""The notifications (Discord and browser) in German: English text → German text, for notify.tr().

The {placeholders} must stay the same (a test checks that). Markdown and Discord timestamps come in through them.
"""

MESSAGES = {
    # test message
    "Test message": "Testnachricht",
    "Notifications from this Archipelago Manager arrive in this channel.":
        "Benachrichtigungen von diesem Archipelago Manager kommen in diesem Kanal an.",
    "Messages about {game} arrive in this channel.": "Nachrichten zu {game} kommen in diesem Kanal an.",

    # game servers
    "{game} is online": "{game} ist online",
    "Planned start: {game}": "Geplanter Start: {game}",
    "The server opens before the start, so everyone can connect and get ready.":
        "Der Server öffnet vor dem Start, damit sich alle verbinden und bereit machen können.",
    "Start": "Start",
    "Server opens": "Server öffnet",
    "Could not open {game}": "{game} konnte nicht geöffnet werden",
    "Server": "Server",
    "Password": "Passwort",
    "Shown on the game page": "Steht auf der Spielseite",
    "Players": "Spieler",
    "{game} crashed": "{game} ist abgestürzt",
    "The server stopped unexpectedly (exit code {code}).\n```\n{error}\n```\n{next_step}":
        "Der Spielserver wurde unerwartet beendet (Exit-Code {code}).\n```\n{error}\n```\n{next_step}",
    "Automatic restarts are turned off.": "Automatische Neustarts sind ausgeschaltet.",
    "It crashed too often, so it is not restarted automatically.":
        "Er ist zu oft abgestürzt und wird deshalb nicht automatisch neu gestartet.",
    "Restarting automatically in {delay} seconds (attempt {attempt} of {limit}).":
        "Automatischer Neustart in {delay} Sekunden (Versuch {attempt} von {limit}).",

    # hints and goals
    "Player {slot}": "Spieler {slot}",
    "**{finder}** found their **{item}** at {location}": "**{finder}** fand **{item}** für sich selbst bei {location}",
    "**{finder}** found **{receiver}**'s **{item}** at {location}":
        "**{finder}** fand **{item}** für **{receiver}** bei {location}",
    "Hinted item found: {item}": "Gegenstand mit Hinweis gefunden: {item}",
    "{line} in {game}.": "{line}, im Spiel {game}.",
    "…and {n} more": "…und {n} weitere",
    "{n} hinted items found in {game}": "{n} Gegenstände mit Hinweis in {game} gefunden",
    "{player} reached their goal": "{player} hat das Ziel erreicht",
    "{who} finished **{game}** in {name}.": "{who} hat **{game}** in {name} abgeschlossen.",
    "Done": "Geschafft",
    "{finished} of {total} players": "{finished} von {total} Spielern",
    "Everyone finished {game}!": "Alle haben {game} geschafft!",
    "All {n} players reached their goal. Congratulations!": "Alle {n} Spieler haben ihr Ziel erreicht. Glückwunsch!",
    "Everyone is done with {game}": "Alle sind mit {game} fertig",
    "{goals} of {n} players reached their goal, the others released their items.":
        "{goals} von {n} Spielern haben ihr Ziel erreicht, die anderen haben ihre Gegenstände freigegeben.",
    # the recap in the message that everyone is done (rooms._recap_fields)
    "Items found": "Gefundene Gegenstände",
    "{n}, {others} of them for others": "{n}, davon {others} für andere",
    "Gave the others the most": "Hat den anderen am meisten gegeben",
    "Hints used": "Genutzte Hinweise",
    "First goal": "Erstes Ziel",
    "{player} after {time}": "{player} nach {time}",
    "Longest without a check": "Am längsten ohne Check",
    "{player}: {time}": "{player}: {time}",
    "Slowest sphere": "Langsamste Sphäre",
    "Sphere {n}, {time} after the one before": "Sphäre {n}, {time} nach der davor",
    # a player says they are stuck
    "{player} is stuck": "{player} hängt fest",
    "In {game}: {note}": "In {game}: {note}",
    "In {game}, waiting for items.": "In {game}, wartet auf Gegenstände.",
    "Hinted items they wait for": "Gegenstände mit Hinweis, auf die gewartet wird",
    "Worlds with their next items": "Welten mit den nächsten Gegenständen",
    "their own world: {n}": "die eigene Welt: {n}",
    "**{item}** at {location} in {finder}'s world": "**{item}** bei {location} in der Welt von {finder}",
    # a player stopped playing while the others play on (reminders.py)
    "Reminder for {player}": "Erinnerung für {player}",
    "{player} has not played {game} for {time}, and the others play on.":
        "{player} hat {game} seit {time} nicht gespielt, und die anderen spielen weiter.",
    "If they cannot play on, they can hand their slot over on the game page.":
        "Wer nicht weiterspielen kann, kann den Slot auf der Spielseite übergeben.",
    "Hinted items of others in their world": "Gegenstände anderer mit Hinweis in dieser Welt",
    "{player}: {n}": "{player}: {n}",
    # a player hands their slot over
    "{owner} hands {player} over to {user}": "{owner} übergibt {player} an {user}",
    "In {game}: {user} can take over the slot ({world}) on its page, with everything found so far.":
        "In {game}: {user} kann den Slot ({world}) auf seiner Seite übernehmen, mit allem, was bisher gefunden wurde.",
    "{player} needs a new player": "{player} sucht einen neuen Spieler",
    "In {game}, {owner} hands over their slot ({world}). Whoever takes it continues where they left off.":
        "In {game} gibt {owner} den Slot ({world}) ab. Wer ihn übernimmt, spielt dort weiter, wo aufgehört wurde.",
    "Note": "Notiz",
    "{user} takes over {player}": "{user} übernimmt {player}",
    "In {game}, from {owner}.": "In {game}, von {owner}.",
    "Time": "Zeit",
    "{d} d {h} h": "{d} T. {h} Std.",
    "{h} h {m} min": "{h} Std. {m} Min.",
    "{m} min": "{m} Min.",

    # generation
    "Job #{id}": "Generierung #{id}",
    "Generated.": "Generiert.",
    "Generated by {user}.": "Generiert von {user}.",
    "From the sign-up round **{name}**.": "Aus der Anmelderunde **{name}**.",
    "New game ready: {name}": "Neues Spiel bereit: {name}",
    "An administrator or player can start it from the game page.":
        "Ein Admin oder Spieler kann es auf der Spielseite starten.",
    "Generation failed: {name}": "Generierung fehlgeschlagen: {name}",
    "Could not generate {name}": "{name} konnte nicht generiert werden",

    # sign-up rounds
    "Sign-ups open: {name}": "Anmeldung geöffnet: {name}",
    "Sign-ups reopened: {name}": "Anmeldung wieder geöffnet: {name}",
    "Enter your YAML until {date} ({when}).": "Reiche deine YAML bis {date} ein ({when}).",
    "Enter your YAML until an administrator closes the sign-ups.":
        "Reiche deine YAML ein, bis ein Admin die Anmeldung schließt.",
    "Games": "Spiele",
    "Any game installed on the server": "Jedes auf dem Server installierte Spiel",
    "Slots per player": "Slots pro Spieler",
    "Sign-ups closed: {name}": "Anmeldung geschlossen: {name}",
    "{n} entry. {next_step}": "{n} Anmeldung. {next_step}",
    "{n} entries. {next_step}": "{n} Anmeldungen. {next_step}",
    "Nobody signed up.": "Niemand hat sich angemeldet.",
    "Generating the game now.": "Das Spiel wird jetzt generiert.",
    "An administrator will generate the game.": "Ein Admin generiert das Spiel.",
    "Sign-ups for {name} close": "Anmeldung für {name} schließt",
    "Sign-ups for {name} close soon": "Anmeldung für {name} schließt bald",
    "Sign-ups close {when} ({date}).": "Die Anmeldung schließt {when} ({date}).",
    "{n} entry so far.": "Bisher {n} Anmeldung.",
    "{n} entries so far.": "Bisher {n} Anmeldungen.",

    # custom games
    "Custom game waiting for approval: {game}": "Eigenes Spiel wartet auf Freigabe: {game}",
    "{user} submitted **{game}**{version} ({file}). An administrator has to approve it before it can be used.":
        "{user} hat **{game}**{version} ({file}) eingereicht. Ein Admin muss es freigeben, bevor es verwendet werden "
        "kann.",
    "{user} wants to add [{repo}](https://github.com/{path}), release {tag} ({file}). Nothing is downloaded until an "
    "administrator approves it.":
        "{user} möchte [{repo}](https://github.com/{path}) hinzufügen, Release {tag} ({file}). Heruntergeladen wird "
        "erst, wenn ein Admin es freigibt.",
    "New version of {game}: {tag}": "Neue Version von {game}: {tag}",
    "{repo} published {latest}; this server has {installed}. An administrator can install it on the Custom AP Worlds "
    "page.":
        "{repo} hat {latest} veröffentlicht; auf diesem Server ist {installed} installiert. Ein Admin kann es auf der "
        "Seite „Eigene AP Worlds“ installieren.",

    # Archipelago updates
    "Archipelago {version} is available": "Archipelago {version} ist verfügbar",
    "This server runs {installed}. Update the container image to get it: on Unraid, Docker → Check for updates → "
    "Apply.":
        "Auf diesem Server läuft {installed}. Aktualisiere das Container-Image, um die neue Version zu bekommen: unter "
        "Unraid Docker → Check for updates → Apply.",

    # browser notifications (push.py): plain text, no Markdown
    "Notifications work": "Benachrichtigungen funktionieren",
    "This is how news about your games will reach this device.":
        "So erreichen dich Neuigkeiten zu deinen Spielen auf diesem Gerät.",
    "A new item for {slot}": "Ein neuer Gegenstand für {slot}",
    "{n} new items for {slot}": "{n} neue Gegenstände für {slot}",
    "{item} from {finder}": "{item} von {finder}",
    "and {n} more": "und {n} weitere",
    "Connect to {address}.": "Verbinde dich mit {address}.",
    "Its page says how to connect.": "Auf seiner Seite steht, wie du dich verbindest.",
    "{n} hinted items found for {slot}": "{n} Gegenstände mit Hinweis für {slot} gefunden",
    "{finder} found it at {location} in {game}.": "{finder} hat ihn bei {location} in {game} gefunden.",
    "{items} in {game}.": "{items} in {game}.",
    "{player} waits for an item from your world": "{player} wartet auf einen Gegenstand aus deiner Welt",
    "{player} waits for {n} items from your world": "{player} wartet auf {n} Gegenstände aus deiner Welt",
    "In {game}: {items}": "In {game}: {items}",
    "{item} at {location}": "{item} bei {location}",
    "{owner} hands {player} over to you": "{owner} übergibt dir {player}",
    "In {game}: take over the slot ({world}) on its page, with everything found so far.":
        "In {game}: Übernimm den Slot ({world}) auf seiner Seite, mit allem, was bisher gefunden wurde.",
    "You have not played {player} in {game} for {time}, and the others play on.":
        "Du hast {player} in {game} seit {time} nicht gespielt, und die anderen spielen weiter.",
    "Others wait for a hinted item in your world.": "Andere warten auf einen Gegenstand mit Hinweis in deiner Welt.",
    "Others wait for {n} hinted items in your world.": "Andere warten auf {n} Gegenstände mit Hinweis in deiner Welt.",
    "It starts in {time}.": "Es startet in {time}.",
    "The server is open: connect to {address}.": "Der Server ist offen: Verbinde dich mit {address}.",
    "Your files and how to connect are on its page.": "Deine Dateien und wie du dich verbindest stehen auf seiner Seite.",
    "Enter your YAML within {time}.": "Reiche deine YAML innerhalb von {time} ein.",
    "They close in {time}, and you have not entered yet.":
        "Sie schließen in {time}, und du hast dich noch nicht angemeldet.",
    # a player at their goal still holds items of players who play on (reminders.py)
    "{player} reached their goal in {game}, but {n} items of players who play on are still in their world.":
        "{player} hat in {game} das Ziel erreicht, aber {n} Gegenstände von Spielern, die weiterspielen, sind noch in dieser Welt.",
    "{player} reached their goal in {game}, but an item of a player who plays on is still in their world.":
        "{player} hat in {game} das Ziel erreicht, aber ein Gegenstand eines Spielers, der weiterspielt, ist noch in dieser Welt.",
    "They can send them out with “Release my items” on the game page.":
        "Mit „Meine Gegenstände freigeben“ auf der Spielseite lassen sie sich verschicken.",
    "Items of others in their world": "Gegenstände anderer in dieser Welt",
    "You reached your goal with {player} in {game}, but {n} items of others are still in your world. Release them on the game page.":
        "Du hast mit {player} in {game} dein Ziel erreicht, aber {n} Gegenstände anderer sind noch in deiner Welt. Gib sie auf der Spielseite frei.",
    "You reached your goal with {player} in {game}, but an item of someone else is still in your world. Release it on the game page.":
        "Du hast mit {player} in {game} dein Ziel erreicht, aber ein Gegenstand von jemand anderem ist noch in deiner Welt. Gib ihn auf der Spielseite frei.",
}
