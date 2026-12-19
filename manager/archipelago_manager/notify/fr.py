"""The notifications (Discord and browser) in French: English text → French text, for notify.tr().

The {placeholders} must stay the same (a test checks that). Markdown and Discord timestamps come in through them.
"""

MESSAGES = {
    # test message
    "Test message": "Message de test",
    "Notifications from this Archipelago Manager arrive in this channel.":
        "Les notifications de cet Archipelago Manager arrivent dans ce canal.",
    "Messages about {game} arrive in this channel.": "Les messages sur {game} arrivent dans ce canal.",

    # game servers
    "{game} is online": "{game} est en ligne",
    "Planned start: {game}": "Départ prévu : {game}",
    "The server opens before the start, so everyone can connect and get ready.":
        "Le serveur ouvre avant le départ, pour que tout le monde puisse se connecter et se préparer.",
    "Start": "Départ",
    "Server opens": "Ouverture du serveur",
    "Could not open {game}": "Impossible d'ouvrir {game}",
    "Server": "Serveur",
    "Password": "Mot de passe",
    "Shown on the game page": "Affiché sur la page de la partie",
    "Players": "Joueurs",
    "{game} crashed": "{game} a planté",
    "The server stopped unexpectedly (exit code {code}).\n```\n{error}\n```\n{next_step}":
        "Le serveur s'est arrêté de façon inattendue (code de sortie {code}).\n```\n{error}\n```\n{next_step}",
    "Automatic restarts are turned off.": "Les redémarrages automatiques sont désactivés.",
    "It crashed too often, so it is not restarted automatically.":
        "Il a planté trop souvent, il n'est donc pas redémarré automatiquement.",
    "Restarting automatically in {delay} seconds (attempt {attempt} of {limit}).":
        "Redémarrage automatique dans {delay} secondes (tentative {attempt} sur {limit}).",

    # hints and goals
    "Player {slot}": "Joueur {slot}",
    "**{finder}** found their **{item}** at {location}": "**{finder}** a trouvé son **{item}** à {location}",
    "**{finder}** found **{receiver}**'s **{item}** at {location}":
        "**{finder}** a trouvé **{item}** pour **{receiver}** à {location}",
    "Hinted item found: {item}": "Objet indiqué trouvé : {item}",
    "{line} in {game}.": "{line} dans {game}.",
    "…and {n} more": "…et {n} de plus",
    "{n} hinted items found in {game}": "{n} objets indiqués trouvés dans {game}",
    "{player} reached their goal": "{player} a atteint son objectif",
    "{who} finished **{game}** in {name}.": "{who} a terminé **{game}** dans {name}.",
    "Done": "Terminé",
    "{finished} of {total} players": "{finished} joueurs sur {total}",
    "Everyone finished {game}!": "Tout le monde a terminé {game} !",
    "All {n} players reached their goal. Congratulations!":
        "Les {n} joueurs ont tous atteint leur objectif. Félicitations !",
    "Everyone is done with {game}": "Tout le monde en a fini avec {game}",
    "{goals} of {n} players reached their goal, the others released their items.":
        "{goals} joueurs sur {n} ont atteint leur objectif, les autres ont libéré leurs objets.",
    # the recap in the message that everyone is done (rooms._recap_fields)
    "Items found": "Objets trouvés",
    "{n}, {others} of them for others": "{n}, dont {others} pour les autres",
    "Gave the others the most": "A le plus donné aux autres",
    "Hints used": "Indices utilisés",
    "First goal": "Premier objectif",
    "{player} after {time}": "{player} après {time}",
    "Longest without a check": "Le plus long sans vérification",
    "{player}: {time}": "{player} : {time}",
    "Slowest sphere": "Sphère la plus lente",
    "Sphere {n}, {time} after the one before": "Sphère {n}, {time} après la précédente",
    # a player says they are stuck
    "{player} is stuck": "{player} est bloqué",
    "In {game}: {note}": "Dans {game} : {note}",
    "In {game}, waiting for items.": "Dans {game}, en attente d'objets.",
    "Hinted items they wait for": "Objets indiqués qu'il attend",
    "Worlds with their next items": "Mondes avec ses prochains objets",
    "their own world: {n}": "son propre monde : {n}",
    "**{item}** at {location} in {finder}'s world": "**{item}** à {location} dans le monde de {finder}",
    # a player stopped playing while the others play on (reminders.py)
    "Reminder for {player}": "Rappel pour {player}",
    "{player} has not played {game} for {time}, and the others play on.":
        "{player} n'a pas joué à {game} depuis {time}, et les autres continuent.",
    "If they cannot play on, they can hand their slot over on the game page.":
        "S'il ne peut pas continuer, il peut confier son slot sur la page de la partie.",
    "Hinted items of others in their world": "Objets indiqués des autres dans son monde",
    "{player}: {n}": "{player} : {n}",
    # a player hands their slot over
    "{owner} hands {player} over to {user}": "{owner} confie {player} à {user}",
    "In {game}: {user} can take over the slot ({world}) on its page, with everything found so far.":
        "Dans {game} : {user} peut reprendre le slot ({world}) sur sa page, avec tout ce qui a été trouvé jusqu'ici.",
    "{player} needs a new player": "{player} cherche un nouveau joueur",
    "In {game}, {owner} hands over their slot ({world}). Whoever takes it continues where they left off.":
        "Dans {game}, {owner} confie son slot ({world}). Celui qui le prend continue là où ça s'est arrêté.",
    "Note": "Note",
    "{user} takes over {player}": "{user} reprend {player}",
    "In {game}, from {owner}.": "Dans {game}, de {owner}.",
    "Time": "Temps",
    "{d} d {h} h": "{d} j {h} h",
    "{h} h {m} min": "{h} h {m} min",
    "{m} min": "{m} min",

    # generation
    "Job #{id}": "Génération n° {id}",
    "Generated.": "Générée.",
    "Generated by {user}.": "Générée par {user}.",
    "From the sign-up round **{name}**.": "Issue de la session d'inscription **{name}**.",
    "New game ready: {name}": "Nouvelle partie prête : {name}",
    "An administrator or player can start it from the game page.":
        "Un administrateur ou un joueur peut la démarrer depuis la page de la partie.",
    "Generation failed: {name}": "La génération a échoué : {name}",
    "Could not generate {name}": "Impossible de générer {name}",

    # sign-up rounds
    "Sign-ups open: {name}": "Inscriptions ouvertes : {name}",
    "Sign-ups reopened: {name}": "Inscriptions rouvertes : {name}",
    "Enter your YAML until {date} ({when}).": "Inscrivez votre YAML jusqu'au {date} ({when}).",
    "Enter your YAML until an administrator closes the sign-ups.":
        "Inscrivez votre YAML jusqu'à ce qu'un administrateur ferme les inscriptions.",
    "Games": "Jeux",
    "Any game installed on the server": "N'importe quel jeu installé sur le serveur",
    "Slots per player": "Slots par joueur",
    "Sign-ups closed: {name}": "Inscriptions fermées : {name}",
    "{n} entry. {next_step}": "{n} inscription. {next_step}",
    "{n} entries. {next_step}": "{n} inscriptions. {next_step}",
    "Nobody signed up.": "Personne ne s'est inscrit.",
    "Generating the game now.": "Génération de la partie en cours.",
    "An administrator will generate the game.": "Un administrateur générera la partie.",
    "Sign-ups for {name} close": "Les inscriptions à {name} ferment",
    "Sign-ups for {name} close soon": "Les inscriptions à {name} ferment bientôt",
    "Sign-ups close {when} ({date}).": "Les inscriptions ferment {when} ({date}).",
    "{n} entry so far.": "{n} inscription pour l'instant.",
    "{n} entries so far.": "{n} inscriptions pour l'instant.",

    # custom games
    "Custom game waiting for approval: {game}": "Jeu personnalisé en attente d'approbation : {game}",
    "{user} submitted **{game}**{version} ({file}). An administrator has to approve it before it can be used.":
        "{user} a proposé **{game}**{version} ({file}). Un administrateur doit l'approuver avant qu'il puisse être "
        "utilisé.",
    "{user} wants to add [{repo}](https://github.com/{path}), release {tag} ({file}). Nothing is downloaded until an "
    "administrator approves it.":
        "{user} veut ajouter [{repo}](https://github.com/{path}), version {tag} ({file}). Rien n'est téléchargé tant "
        "qu'un administrateur ne l'a pas approuvé.",
    "New version of {game}: {tag}": "Nouvelle version de {game} : {tag}",
    "{repo} published {latest}; this server has {installed}. An administrator can install it on the Custom AP Worlds "
    "page.":
        "{repo} a publié {latest} ; ce serveur a {installed}. Un administrateur peut l'installer sur la page AP "
        "Worlds personnalisés.",

    # Archipelago updates
    "Archipelago {version} is available": "Archipelago {version} est disponible",
    "This server runs {installed}. Update the container image to get it: on Unraid, Docker → Check for updates → "
    "Apply.":
        "Ce serveur utilise {installed}. Mettez à jour l'image du conteneur pour l'obtenir : sur Unraid, Docker → "
        "Check for updates → Apply.",

    # browser notifications (push.py): plain text, no Markdown
    "Notifications work": "Les notifications fonctionnent",
    "This is how news about your games will reach this device.":
        "Voici comment les nouvelles de vos parties arriveront sur cet appareil.",
    "A new item for {slot}": "Un nouvel objet pour {slot}",
    "{n} new items for {slot}": "{n} nouveaux objets pour {slot}",
    "{item} from {finder}": "{item} de {finder}",
    "and {n} more": "et {n} de plus",
    "Connect to {address}.": "Connectez-vous à {address}.",
    "Its page says how to connect.": "Sa page indique comment se connecter.",
    "{n} hinted items found for {slot}": "{n} objets indiqués trouvés pour {slot}",
    "{finder} found it at {location} in {game}.": "{finder} l'a trouvé à {location} dans {game}.",
    "{items} in {game}.": "{items} dans {game}.",
    "{player} waits for an item from your world": "{player} attend un objet de votre monde",
    "{player} waits for {n} items from your world": "{player} attend {n} objets de votre monde",
    "In {game}: {items}": "Dans {game} : {items}",
    "{item} at {location}": "{item} à {location}",
    "{owner} hands {player} over to you": "{owner} vous confie {player}",
    "In {game}: take over the slot ({world}) on its page, with everything found so far.":
        "Dans {game} : reprenez le slot ({world}) sur sa page, avec tout ce qui a été trouvé jusqu'ici.",
    "You have not played {player} in {game} for {time}, and the others play on.":
        "Vous n'avez pas joué {player} dans {game} depuis {time}, et les autres continuent.",
    "Others wait for a hinted item in your world.": "D'autres attendent un objet indiqué dans votre monde.",
    "Others wait for {n} hinted items in your world.": "D'autres attendent {n} objets indiqués dans votre monde.",
    "It starts in {time}.": "Elle commence dans {time}.",
    "The server is open: connect to {address}.": "Le serveur est ouvert : connectez-vous à {address}.",
    "Your files and how to connect are on its page.": "Vos fichiers et comment se connecter sont sur sa page.",
    "Enter your YAML within {time}.": "Envoyez votre YAML d'ici {time}.",
    "They close in {time}, and you have not entered yet.":
        "Elles ferment dans {time}, et vous ne vous êtes pas encore inscrit.",
    # a player at their goal still holds items of players who play on (reminders.py)
    "{player} reached their goal in {game}, but {n} items of players who play on are still in their world.":
        "{player} a atteint son objectif dans {game}, mais {n} objets de joueurs qui continuent sont encore dans son monde.",
    "{player} reached their goal in {game}, but an item of a player who plays on is still in their world.":
        "{player} a atteint son objectif dans {game}, mais un objet d'un joueur qui continue est encore dans son monde.",
    "They can send them out with “Release my items” on the game page.":
        "Il peut les envoyer avec « Libérer mes objets » sur la page de la partie.",
    "Items of others in their world": "Objets des autres dans son monde",
    "You reached your goal with {player} in {game}, but {n} items of others are still in your world. Release them on the game page.":
        "Vous avez atteint votre objectif avec {player} dans {game}, mais {n} objets d'autres joueurs sont encore dans votre monde. Libérez-les sur la page de la partie.",
    "You reached your goal with {player} in {game}, but an item of someone else is still in your world. Release it on the game page.":
        "Vous avez atteint votre objectif avec {player} dans {game}, mais un objet d'un autre joueur est encore dans votre monde. Libérez-le sur la page de la partie.",
}
