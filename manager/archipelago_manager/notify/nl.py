"""The notifications (Discord and browser) in Dutch: English text → Dutch text, for notify.tr().

The {placeholders} must stay the same (a test checks that). Markdown and Discord timestamps come in through them.
"""

MESSAGES = {
    # test message
    "Test message": "Testbericht",
    "Notifications from this Archipelago Manager arrive in this channel.":
        "Meldingen van deze Archipelago Manager komen in dit kanaal binnen.",
    "Messages about {game} arrive in this channel.": "Berichten over {game} komen in dit kanaal binnen.",

    # game servers
    "{game} is online": "{game} is online",
    "Planned start: {game}": "Geplande start: {game}",
    "The server opens before the start, so everyone can connect and get ready.":
        "De server gaat vóór de start open, zodat iedereen kan verbinden en zich klaarmaken.",
    "Start": "Start",
    "Server opens": "Server gaat open",
    "Could not open {game}": "{game} kon niet worden geopend",
    "Server": "Server",
    "Password": "Wachtwoord",
    "Shown on the game page": "Staat op de spelpagina",
    "Players": "Spelers",
    "{game} crashed": "{game} is gecrasht",
    "The server stopped unexpectedly (exit code {code}).\n```\n{error}\n```\n{next_step}":
        "De server is onverwacht gestopt (exitcode {code}).\n```\n{error}\n```\n{next_step}",
    "Automatic restarts are turned off.": "Automatisch herstarten staat uit.",
    "It crashed too often, so it is not restarted automatically.":
        "Hij is te vaak gecrasht en wordt daarom niet automatisch herstart.",
    "Restarting automatically in {delay} seconds (attempt {attempt} of {limit}).":
        "Automatische herstart over {delay} seconden (poging {attempt} van {limit}).",

    # hints and goals
    "Player {slot}": "Speler {slot}",
    "**{finder}** found their **{item}** at {location}": "**{finder}** vond zijn **{item}** bij {location}",
    "**{finder}** found **{receiver}**'s **{item}** at {location}":
        "**{finder}** vond **{item}** van **{receiver}** bij {location}",
    "Hinted item found: {item}": "Item met hint gevonden: {item}",
    "{line} in {game}.": "{line} in {game}.",
    "…and {n} more": "…en nog {n}",
    "{n} hinted items found in {game}": "{n} items met hint gevonden in {game}",
    "{player} reached their goal": "{player} heeft zijn doel bereikt",
    "{who} finished **{game}** in {name}.": "{who} heeft **{game}** in {name} uitgespeeld.",
    "Done": "Klaar",
    "{finished} of {total} players": "{finished} van {total} spelers",
    "Everyone finished {game}!": "Iedereen heeft {game} uitgespeeld!",
    "All {n} players reached their goal. Congratulations!": "Alle {n} spelers hebben hun doel bereikt. Gefeliciteerd!",
    "Everyone is done with {game}": "Iedereen is klaar met {game}",
    "{goals} of {n} players reached their goal, the others released their items.":
        "{goals} van {n} spelers hebben hun doel bereikt, de anderen hebben hun items vrijgegeven.",
    # the recap in the message that everyone is done (rooms._recap_fields)
    "Items found": "Gevonden items",
    "{n}, {others} of them for others": "{n}, waarvan {others} voor anderen",
    "Gave the others the most": "Gaf de anderen het meest",
    "Hints used": "Gebruikte hints",
    "First goal": "Eerste doel",
    "{player} after {time}": "{player} na {time}",
    "Longest without a check": "Langst zonder check",
    "{player}: {time}": "{player}: {time}",
    "Slowest sphere": "Traagste sfeer",
    "Sphere {n}, {time} after the one before": "Sfeer {n}, {time} na de vorige",
    # a player says they are stuck
    "{player} is stuck": "{player} zit vast",
    "In {game}: {note}": "In {game}: {note}",
    "In {game}, waiting for items.": "In {game}, wacht op items.",
    "Hinted items they wait for": "Items met hint waarop gewacht wordt",
    "Worlds with their next items": "Werelden met de volgende items",
    "their own world: {n}": "de eigen wereld: {n}",
    "**{item}** at {location} in {finder}'s world": "**{item}** bij {location} in de wereld van {finder}",
    # a player stopped playing while the others play on (reminders.py)
    "Reminder for {player}": "Herinnering voor {player}",
    "{player} has not played {game} for {time}, and the others play on.":
        "{player} heeft {game} al {time} niet gespeeld, en de anderen spelen door.",
    "If they cannot play on, they can hand their slot over on the game page.":
        "Wie niet verder kan spelen, kan het slot overdragen op de spelpagina.",
    "Hinted items of others in their world": "Items met hint van anderen in deze wereld",
    "{player}: {n}": "{player}: {n}",
    # a player hands their slot over
    "{owner} hands {player} over to {user}": "{owner} draagt {player} over aan {user}",
    "In {game}: {user} can take over the slot ({world}) on its page, with everything found so far.":
        "In {game}: {user} kan het slot ({world}) op de pagina ervan overnemen, met alles wat tot nu toe gevonden is.",
    "{player} needs a new player": "{player} zoekt een nieuwe speler",
    "In {game}, {owner} hands over their slot ({world}). Whoever takes it continues where they left off.":
        "In {game} draagt {owner} het slot ({world}) over. Wie het overneemt, speelt verder waar er gestopt is.",
    "Note": "Notitie",
    "{user} takes over {player}": "{user} neemt {player} over",
    "In {game}, from {owner}.": "In {game}, van {owner}.",
    "Time": "Tijd",
    "{d} d {h} h": "{d} d {h} u",
    "{h} h {m} min": "{h} u {m} min",
    "{m} min": "{m} min",

    # generation
    "Job #{id}": "Generatie #{id}",
    "Generated.": "Gegenereerd.",
    "Generated by {user}.": "Gegenereerd door {user}.",
    "From the sign-up round **{name}**.": "Uit de aanmeldronde **{name}**.",
    "New game ready: {name}": "Nieuw spel klaar: {name}",
    "An administrator or player can start it from the game page.":
        "Een beheerder of speler kan het starten op de spelpagina.",
    "Generation failed: {name}": "Genereren mislukt: {name}",
    "Could not generate {name}": "{name} kon niet worden gegenereerd",

    # sign-up rounds
    "Sign-ups open: {name}": "Aanmeldingen open: {name}",
    "Sign-ups reopened: {name}": "Aanmeldingen heropend: {name}",
    "Enter your YAML until {date} ({when}).": "Schrijf je YAML in tot {date} ({when}).",
    "Enter your YAML until an administrator closes the sign-ups.":
        "Schrijf je YAML in tot een beheerder de aanmeldingen sluit.",
    "Games": "Spellen",
    "Any game installed on the server": "Elk spel dat op de server is geïnstalleerd",
    "Slots per player": "Slots per speler",
    "Sign-ups closed: {name}": "Aanmeldingen gesloten: {name}",
    "{n} entry. {next_step}": "{n} inschrijving. {next_step}",
    "{n} entries. {next_step}": "{n} inschrijvingen. {next_step}",
    "Nobody signed up.": "Niemand heeft zich ingeschreven.",
    "Generating the game now.": "Het spel wordt nu gegenereerd.",
    "An administrator will generate the game.": "Een beheerder genereert het spel.",
    "Sign-ups for {name} close": "De aanmeldingen voor {name} sluiten",
    "Sign-ups for {name} close soon": "De aanmeldingen voor {name} sluiten binnenkort",
    "Sign-ups close {when} ({date}).": "De aanmeldingen sluiten {when} ({date}).",
    "{n} entry so far.": "Tot nu toe {n} inschrijving.",
    "{n} entries so far.": "Tot nu toe {n} inschrijvingen.",

    # custom games
    "Custom game waiting for approval: {game}": "Eigen spel wacht op goedkeuring: {game}",
    "{user} submitted **{game}**{version} ({file}). An administrator has to approve it before it can be used.":
        "{user} heeft **{game}**{version} ({file}) ingediend. Een beheerder moet het goedkeuren voordat het gebruikt "
        "kan worden.",
    "{user} wants to add [{repo}](https://github.com/{path}), release {tag} ({file}). Nothing is downloaded until an "
    "administrator approves it.":
        "{user} wil [{repo}](https://github.com/{path}) toevoegen, release {tag} ({file}). Er wordt niets gedownload "
        "tot een beheerder het goedkeurt.",
    "New version of {game}: {tag}": "Nieuwe versie van {game}: {tag}",
    "{repo} published {latest}; this server has {installed}. An administrator can install it on the Custom AP Worlds "
    "page.":
        "{repo} heeft {latest} gepubliceerd; deze server heeft {installed}. Een beheerder kan het installeren op de "
        "pagina Eigen AP Worlds.",

    # Archipelago updates
    "Archipelago {version} is available": "Archipelago {version} is beschikbaar",
    "This server runs {installed}. Update the container image to get it: on Unraid, Docker → Check for updates → "
    "Apply.":
        "Deze server draait {installed}. Werk de containerimage bij om hem te krijgen: op Unraid Docker → Check for "
        "updates → Apply.",

    # browser notifications (push.py): plain text, no Markdown
    "Notifications work": "Meldingen werken",
    "This is how news about your games will reach this device.":
        "Zo komt nieuws over je spellen op dit apparaat binnen.",
    "A new item for {slot}": "Een nieuw item voor {slot}",
    "{n} new items for {slot}": "{n} nieuwe items voor {slot}",
    "{item} from {finder}": "{item} van {finder}",
    "and {n} more": "en {n} meer",
    "Connect to {address}.": "Verbind met {address}.",
    "Its page says how to connect.": "Op de pagina staat hoe je verbindt.",
    "{n} hinted items found for {slot}": "{n} items met hint gevonden voor {slot}",
    "{finder} found it at {location} in {game}.": "{finder} vond het bij {location} in {game}.",
    "{items} in {game}.": "{items} in {game}.",
    "{player} waits for an item from your world": "{player} wacht op een item uit jouw wereld",
    "{player} waits for {n} items from your world": "{player} wacht op {n} items uit jouw wereld",
    "In {game}: {items}": "In {game}: {items}",
    "{item} at {location}": "{item} bij {location}",
    "{owner} hands {player} over to you": "{owner} draagt {player} aan je over",
    "In {game}: take over the slot ({world}) on its page, with everything found so far.":
        "In {game}: neem de slot ({world}) over op de pagina, met alles wat tot nu toe gevonden is.",
    "You have not played {player} in {game} for {time}, and the others play on.":
        "Je hebt {player} in {game} al {time} niet gespeeld, en de anderen spelen door.",
    "Others wait for a hinted item in your world.": "Anderen wachten op een item met hint in jouw wereld.",
    "Others wait for {n} hinted items in your world.": "Anderen wachten op {n} items met hint in jouw wereld.",
    "It starts in {time}.": "Het begint over {time}.",
    "The server is open: connect to {address}.": "De server is open: verbind met {address}.",
    "Your files and how to connect are on its page.": "Je bestanden en hoe je verbindt staan op de pagina.",
    "Enter your YAML within {time}.": "Stuur je YAML binnen {time} in.",
    "They close in {time}, and you have not entered yet.":
        "Ze sluiten over {time}, en je hebt je nog niet ingeschreven.",
    # a player at their goal still holds items of players who play on (reminders.py)
    "{player} reached their goal in {game}, but {n} items of players who play on are still in their world.":
        "{player} heeft in {game} het doel bereikt, maar {n} items van spelers die doorspelen liggen nog in die wereld.",
    "{player} reached their goal in {game}, but an item of a player who plays on is still in their world.":
        "{player} heeft in {game} het doel bereikt, maar een item van een speler die doorspeelt ligt nog in die wereld.",
    "They can send them out with “Release my items” on the game page.":
        "Met „Mijn items vrijgeven” op de spelpagina gaan ze op weg.",
    "Items of others in their world": "Items van anderen in die wereld",
    "You reached your goal with {player} in {game}, but {n} items of others are still in your world. Release them on the game page.":
        "Je hebt met {player} in {game} je doel bereikt, maar {n} items van anderen liggen nog in jouw wereld. Geef ze vrij op de spelpagina.",
    "You reached your goal with {player} in {game}, but an item of someone else is still in your world. Release it on the game page.":
        "Je hebt met {player} in {game} je doel bereikt, maar een item van iemand anders ligt nog in jouw wereld. Geef het vrij op de spelpagina.",
}
