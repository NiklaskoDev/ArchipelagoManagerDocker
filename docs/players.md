# Playing

What players do in the web UI: their YAMLs, their games and slots, the tracker, the text client, and more.

1. **My YAMLs** → upload your YAML, or *New YAML* and pick your game: its options open as a form (see
   [The options form](#the-options-form)). The editor checks the file when you save and tells you what is wrong. The
   player name is the slot name in the game. The list is grouped by game, as on *Generate*: a click on a game opens or
   closes its YAMLs, *Expand all* opens every group, and a YAML of several games is under *Several games* at the end.
   The groups you opened stay open while the browser tab is open. The search above the list finds a YAML by its file,
   player name or game, and opens the groups it finds something in.
   - *Check* next to a YAML asks Archipelago whether the generator would take it, without generating anything, and
     lists what it finds in Archipelago's own words: option values it does not take (with what it does), item and
     location names it does not know (with the name it guesses you meant), games that are not installed, and, as
     warnings, option names it would silently ignore, such as a typo. Unlike a generation, it does not stop at the
     first problem, and it tries every value and every game the file gives a weight to, not just one roll. In the
     editor, *Check* takes the file as it is there, saved or not. What only shows when a seed is made, such as items
     that cannot be placed with these options, is beyond it.
2. When an admin generates a game with your YAML, or uploads a game with a slot of that name, it appears under
   **Games** with the server address, password, your slot name and your files. If the game allows it you can *claim*
   a slot yourself ("This is mine"). *Leave slot* (under *Connect*) gives a slot up: it stays in the game with
   everything found in it, for someone else to take, and you can claim it back only while the game allows claiming and
   nobody else has. The search above the list finds a game by its name, its worlds or your slot name.
   A game with many worlds shows the first six there (one missing on this server first); *+N more* shows the rest.
   - A game's page has five tabs. **Play**: *Connect* (the address, the password, and your slot with its files and
     what you do with it; and the spectator page and its overlay for OBS, if the game has a spectator link, to pass on
     or to put in your stream), and *Chat and activity*. **Players**: everyone's slots, with their owner,
     progress and status, and *Progress over time*. A click on a column heading puts the slots in its order, and a
     second click turns it around (on a phone, pick the order above the list); the order stays for your next visit.
     An owner's name opens their player card: their picture, how many
     games and goals they have, and how many games you played together, with *Add friend* (*Accept friend request*
     when they asked you first; *friend* when you are friends already) and *Profile* (see *Profiles* below). Whoever
     runs the game, who sees the owner in a list to pick from, opens the card with the slot's name. **Tracker**: your slot's items, locations and
     hints (4. below). **Spheres**: every location
     found so far, by its logical sphere (12. below). **Manage**, for whoever runs the game. The address keeps the
     tab, so a link or a reload opens the same one.
3. Download your patch file(s), patch your game, and connect with the Archipelago client of your game. If the game is
   *Asleep*, opening its page wakes it up: connect once it shows *Running*. When there was no port free for it while
   it slept, it may come back on a different port, so take the address from the page.
   - *Open in Archipelago* next to your slot name does the connecting for you, if Archipelago is installed on your
     computer: its Launcher opens the client of your game, with the address, your slot name and the password filled
     in. A game without a password gets `None` in the link, as on archipelago.gg. Only a few games' clients take such
     a link (`archipelago://`, for instance TUNIC, The Messenger and Starcraft 2): the Launcher then lets you pick
     between that client and the Text Client. For all other games, such as those played through BizHawk or SNI, it
     opens the Text Client, connected to your slot, and you start the game's own client yourself. This is the
     Launcher's rule, the same for links from archipelago.gg. The button is on your game's card on the dashboard, in
     the list of games and on the game page (under *Connect*), whenever the game's server is running. In the list it
     is *Play*; with several slots of yours in the game, it asks which one.
4. While you play, the game page's **Tracker** tab shows the items you received (and from whom), the locations you
   still have to check, and your hints: where your items are, and which items of other players are in your world. It
   is read from the server's save, so it can be up to a minute behind. A game with many locations lists them by place
   (the part of their names before " - " or a bracket), each place a box that opens, with how many are left of it;
   the filter opens the places it finds something in.
   - **When items came:** *Received* says when the last one of each item arrived (point at it for the date and
     time). Click a column's header to sort by it, and again to turn the order around; *Received* puts the newest
     first. On a phone, pick the order in the list above the items. Your browser remembers the order. Back after a
     while away, the items that came since your last visit are marked *new* (*1 new* when only some of them are) until
     you put the summary at the top of the page away. Items from the starting inventory or sent from the server
     console have no time, and neither do items received before this server hosted the game.
   - It also shows your hint points, what a hint costs, and how many hints they buy (or how many checks until the
     next one).
   - **Who am I waiting on?** Stuck, and no idea whom to ask? The button tells you whose worlds hold the next of your
     progression items nobody found yet (those in the earliest logical sphere among them, as the *Spheres* tab counts
     them) and how many in each, and how many are left in all: only worlds and counts, never which items or where. It
     shows on a click only, as it tells a little of the spoiler, and not at all in a race.
   - **Mark your hints**, as in Archipelago's own client: next to each hint for one of your items, choose *Priority*
     (you need it), *No priority*, or *Avoid* (you can do without it, a trap say). Whoever has the item in their world
     sees it in their client and in their tracker, which lists the items the others need most first. It needs the
     server running; the manager sends it in your name, like the text client below.
   - **Release my items** (`!release`: everything still in your world goes to its players) and **Collect my items**
     (`!collect`: everything of yours still in other worlds comes to you) appear when the game's rules let you use
     them, for example only after your goal. Otherwise the tracker says when they become available, or that they
     happen by themselves at your goal. Both ask before they act, as neither can be undone. The manager sends the
     command in your name, like the text client below, and shows the server's answer.
5. The **Text client** (*Chat and activity* on the game page, switched to *Text client*; the page remembers which of
   the two you looked at) does what Archipelago's text client does, in the browser: *Connect*, then chat
   with everyone in the multiworld or type the server's commands, such as `!hint Hookshot` (a hint for an item; the
   names of your items are suggested as you type), `!hint_location`, `!remaining` or `!help`. It shows what happens in
   the multiworld (items sent and found, hints, chat) in Archipelago's colors; *Only messages about me* hides the rest.
   - The manager connects to the server for you, as your slot with Archipelago's `TextOnly` tag: the other players
     see you as "viewing", and it neither receives items nor checks locations, so it does not get in the way of your
     game's own client.
   - The connection stays open while the page is open (also across a reload, with the messages so far) and closes
     about a minute and a half after you leave the page, or right away with *Disconnect*.
   - Commands that start with `/` belong to Archipelago's own clients and are not available here; the **Tracker** tab
     shows what `/received` and `/missing` would.
6. **Activity**, the other view of *Chat and activity*, follows what happens in the multiworld, for every player in
   the game: chat, items
   sent and found, hints, who joins and leaves, goals, releases and collects, and the countdown. It is read from the
   server's log as it runs and kept with the game, so it is there for players who were not connected, with the time
   of each line. Filter it by chat, items, hints, or joins and goals, or show only what concerns your own slots. The
   server's own output, the console and remote administration (`!admin`) are not shown. Colors as in Archipelago's text
   client: your slots in magenta, the other players in gold, locations in green, and items by their kind:
   progression in purple, useful in blue, traps in salmon, filler in cyan.
   - While the game page is open in a background tab, its title counts what is new for you, such as
     *(3) Friday Async*: what the others say in the chat, the items they send you, and hints for their items in your
     world. Back on the tab, the count goes.
7. **While you were away:** come back to a game page after more than ten minutes and a card at the top sums up what
   happened since your last visit: the items others sent you (and from whom), open hints between you and the others
   (your items in their worlds, their items waiting in yours), who got stuck, who reached their goal or released their
   items, and how many chat messages came in. It stays, also after a reload, until you press *Got it*. The page counts
   as visited while it is open and in view; a tab in the background counts as away.
8. **Your status:** *Set status* next to your slot under *Connect*, or a click on your slot's status under
   *Players*, tells the others how you are doing: *Playing*, *Stuck* (waiting for items, "BK"), or *On a break*, with a
   short note such as "need the Hookshot". Everyone in the game sees it next to the slot (also under *Players*) and in
   the activity, and the Discord channel hears when someone is stuck, with where the items hinted for them are, so
   whoever holds one knows (one message per player in ten minutes). Choosing *Stuck* offers *Who am I waiting on?*
   (see the tracker above), and *Tell the others whose worlds hold my next items* adds those worlds and counts to the
   Discord message. Whoever runs the game can set any player's status
   the same way. Reaching your goal, releasing your items, the game going to the archive or giving up the slot
   clears it.
9. **Handing your slot over:** no time to finish? *Hand over* next to your slot under *Connect* offers your slot to
   a user you name, or to whoever takes it (everyone who can see the game: its players, or every user if the game is
   visible to all). Whoever *takes it over* becomes the slot's player with everything found so far: its files, its YAML
   (copied into their YAMLs) and its progress, and plays on with the same slot name. Until then the slot stays
   yours, and *Take back* ends the offer. A user it is offered to sees the game on their dashboard (*Slots looking for
   a player*) even if they are not in it yet, and can say *No, thanks*. With *only one slot each*, someone who already
   has a slot cannot take another one. The activity and the Discord channel hear about the offer and the takeover.
10. **Reminders:** a game can remind its players when they have not played for a few days (three by default, set by
    the admin and per game) while the others play on. A card on the dashboard (*Games waiting for you*) and on the game
    page says so, with *Set status* and *Hand over*, and the Discord channel posts a reminder, which mentions you if you
    ticked *You have not played a game for a while* under *Discord mentions…* (and comes as a
    [browser notification](#browser-notifications) if you turned those on); it says how many hinted items of the
    others are waiting in your world. It comes again after as many days, three times at most. Playing on, setting a
    status or taking over the slot counts as playing; on *a break* you are not reminded, nor once you reached your
    goal, released your items or offer your slot.
    **After your goal:** unless the server releases your items by itself at the goal (release *auto*), the items of the
    others that are still in your world stay there until you release them. The game page says so with a card and a
    *Release my items* button, the players whose items they are see how many of theirs you still hold, and the slots
    list shows *still holds … items for others*. An hour after your goal the Discord channel (and the
    [browser notification](#browser-notifications), as above) reminds you, then again after as many days as above,
    three times at most, as long as players who still play wait for them. Where the server lets only whoever runs the
    game release (release *disabled*), the card says so and they can do it for you (*Release for them*).
11. **Progress over time** (the game page's *Players* tab) charts every player's share of their locations checked, from
    the first check on, with a dot where someone reached their goal. The thicker *Total* line is the whole game: all
    locations checked out of all of them, as the game's progress bar counts them, so a bigger world weighs more. Point
    at the chart (or focus it and use the arrow keys) for everyone's numbers at that moment; pressing a name in the
    legend brings that line to the front. There are eight
    colors: the ninth to sixteenth player get them again with a dashed line, the seventeenth to twenty-fourth with a
    dotted one. With more than 24 players, your own slots are in color and the others gray. While the game runs, the
    slots below it show each
    player's progress, and when they reached their goal; once it is over, a table of results lists who reached their
    goal first, and after how long, then who got furthest. A player who released their items (`!release`, or *Release
    my items* in the tracker) without reaching their goal is *Released*: done all the same, listed after those who
    reached their goal.
    Above the results, the **Recap**: the playing time, how many items were found and how many of them went to other
    players, whose world gave the others the most, the hints used, the first and the last goal, the *slowest sphere*
    (the one the game took longest to get to, from half of the locations of the sphere before it being found to half
    of its own), and per player the items they gave the others, their hints and their longest stretch without a check.
    The Discord message that everyone is done brings the same. It needs the server to have run here: the finds before
    that (a game taken over from archipelago.gg) and what the activity no longer reaches back to are left out.
12. **Spheres** (the game page's *Spheres* tab) lists every location found so far by its logical sphere, as
    Archipelago's own sphere tracker does: sphere 1 can be reached from the start, sphere 2 with the items found in
    sphere 1, and so on, so the spheres show how far the multiworld has come and where it waits. Each sphere shows how
    many of its locations are found, whose are still open and how many (only how many, not which), and opens to its
    finds: who found what for whom, and where. The spheres that are partly found are open at first; *Collapse all*
    closes every sphere, so that in a big game you can open just the ones you want, and *Expand all* opens them all.
    The filter finds a player, an item or a location in all of them, and opens each sphere it finds something in. Locations whose item cannot be sent are left out, so the numbers
    can differ from the playthrough in the spoiler log. A multiworld from an Archipelago version that did not record
    spheres yet has none to show. Like *Activity*, it is for everyone who sees the game.
13. **Archive:** *Games → Archive* lists the games you were in that are over, *Finished* (every player reached their
    goal or released their items) or *Aborted* (moved there before that), with when they ended, the playing time, how
    many reached their goal (and how many released instead), and a link to the results. Filter by outcome or search by game, world or slot name.

**Generating your own games** (when an admin lets players generate, *Admin → Settings*): *Generate* works as it does
for admins, with your own YAMLs and those your friends share with you (see *Friends* below). Picking a friend's
YAML puts that friend in the game: their slot is theirs, and the game shows up under their games. So that one player
cannot fill the server, a game you generate has at most 15 worlds, you can have 3 unfinished games of your own at a time (generations still under way
count), and one of them running (a game asleep until its players come back counts as running). *Generate* shows how
many you have left. When a game of yours will not be played to the end, *Move to the archive* on its page lists it as
aborted, stops its server and frees its place; *Back to the running games* takes it out again while you have a place
free (a game everyone finished stays in the archive). A game you
generate with *start the server when done* while another of yours runs is generated but not started. Organizers and
administrators have none of these limits, and they can start a game of yours while another one runs.

**Friends:** *Friends* in the user menu (top right) opens the page where you add someone by their user name (as it
shows next to their slots), or *Add friend* on their player card (their name on a game's **Players** tab). They see your request on their dashboard and on their **Friends** page, and the user button
counts the requests waiting for them; once they accept you are friends; asking someone who has
asked you already accepts their request. *Take back* withdraws a request of yours, *Decline* turns one down, *Remove*
ends a friendship. **People you played with** suggests those who had slots in your games. Friends can share YAMLs
with each other alone, and generate games with each other in (see *Generating your own games* above).

**Profiles:** *My profile* in the user menu, *Profile* on a player card and the names on the **Friends** page open a
player's profile: their games (ongoing, finished, aborted), goals reached, locations checked, their fastest goal and
the average time to one (from the start of the game, or of the race), friends, games they generated and YAMLs, the
worlds they play most (each bar measured against the most played one, its solid part the slots that reached their
goal), and their latest games with their slots, progress and status. Everyone signed in can open
anyone's profile. The numbers count all of a player's games, but only the games you can open yourself are named or
listed.

**Sharing YAMLs:** *Share…* next to one of your YAMLs offers it to **every player on this server**, to **all your
friends** (also those you add later), or to **only the friends you choose**; the same dialog changes that later or
*Stop sharing*. The badge next to the YAML says who sees it. Ending a friendship stops sharing by name between the
two of you; a YAML shared with that friend alone is then no longer shared at all. YAMLs others share with you are
listed under **Shared by players** on **My YAMLs** (also reachable from *New YAML*), grouped by game the same way
and with a search of its own that also finds who shares a YAML, with your friends' marked *friend*: look at one,
download it, or *Copy* it into your own YAMLs. The copy asks for your player name and puts it into the file in place
of the original one (everything else, comments included, stays as it is); a file with several players is copied as it
is, so change the names in the editor. The copy is yours: neither the copy nor the original changes when
the other does. Administrators can stop sharing any YAML.

**Rolling a YAML:** a YAML can leave things to chance: weights over several values (`full: 50, minimal: 50`),
random ranges, triggers, even the game. *Roll* in the YAML editor rolls it once the way the generator does, with
Archipelago's own code, and shows the file that comes out: a game and one value per option. *Roll again* for another
outcome, *Use it* to put that outcome into the editor, in place of the weights, without leaving the page; *Save* then
keeps it, to play exactly that one. (Unsaved, the YAML keeps its weights: every generation rolls them anew.)

**Sign-ups:** open rounds are on the dashboard and under **Sign-ups**. *Join* → pick one of your YAMLs or upload a
YAML. It is checked against the round's rules right away (allowed games, how many slots each player may enter). A
player name someone else in the round has is fine: when the game is generated, the second one becomes *Name2*, the
third *Name3*, and so on. A file with several players, its documents separated by `---`, takes a slot for each of them, so it
cannot bring more games into a round of one per player. Your entry is a copy: if you edit the YAML afterwards, the
round page offers to use the new version. You can withdraw until the round closes. A round you entered stays on your
dashboard after it closes, and **Games** says that its game is coming (*being generated*, or *closed* while it waits
for the organizer), until the game is there and takes its place. *Add to calendar* on a round with a deadline puts the
deadline into your calendar, with a reminder a day before (an hour, if it is closer than that).

## The options form

Every YAML opens in two tabs: **Options**, a form with one field per option of the game, and **YAML**, the file
itself. Both edit the same file, so switch whenever you like.

- The fields come from Archipelago: the same options, groups, descriptions, defaults and limits as the player options
  page on archipelago.gg, for every installed game. That includes **custom games**: an APWorld's own options show up as
  soon as it is installed.
- Choices, numbers (with their named values such as *Normal (50)*), on/off switches, your own text where a game takes
  one (a boss plando in A Link to the Past, say), items and locations to pick by name (local items, start inventory,
  excluded locations, …). *Random* lets Archipelago choose when it generates. *Find an option* narrows a long form down,
  and a game's own presets set everything at once.
- What the form cannot show stays in the file as it is: weights over several values (`full: 50, minimal: 50`), random
  ranges, plando, triggers and keys it does not know. The form says which. Only when you change something in the form
  is the file written anew, and then comments in it are not kept; edit in the YAML tab if they matter to you.
- A file with several players, or one whose game is picked at random, opens as YAML only.
- *Start from the documented template instead* (YAML tab of a new YAML) gives the template with every option
  explained in comments.

## Browser notifications

*Browser notifications…* in the user menu brings news about your games to that device, also while no page of the
manager is open: a browser on your computer, or your phone. *Turn on in this browser*, allow notifications when the
browser asks, and *Send a test*. Under *Tell me when*, untick what you do not want to hear about (it holds for all your
browsers):

- **Someone found an item for you while you were not playing:** one notification for the items others sent to your slot
  while no client of yours was connected to play (the text client and trackers do not count), a minute after the first
  one, with the latest items and who found them. More items replace it instead of piling up, at most every ten
  minutes. Connecting to play clears what has gathered.
- **Someone found an item that was hinted for you:** which item, who found it and where (several found at once come
  together). Read from the server's save, so it comes up to a minute later.
- **Someone in a game you play in is stuck:** if their hints say they wait for items in your world, you are told
  which ones and where; when nobody's world is known, everyone else in the game hears that they are stuck.
- **You have not played a game for a while and the others play on:** the reminder (*Reminders* above), with how many
  hinted items others wait for in your world.
- **A slot is offered to you, or looks for a new player**, **a new game you play in is ready**, **a game you play in is
  online** (or has a planned start), **sign-ups open**, and **sign-ups close soon and you have not entered yet**.

A click on a notification opens the page it is about. Notifications come in the language the web UI had in that
browser (changing it there changes them too), and do not need the admin to have set up Discord. *Also on* lists your
other browsers, each with *Remove*; signing out turns them off in that browser. At most 20 browsers per account.

- Browsers allow notifications only on secure pages: the web UI behind HTTPS (see
  [Reaching your games](configuration.md#reaching-your-games)), or opened as `http://localhost`. On a plain `http://`
  address in the local network, the dialog says so.
- **Install as an app:** the web UI can be installed like an app (Chrome or Edge: the install button in the address
  bar; Android: *Add to Home screen*). On an **iPhone or iPad** (iOS 16.4 or later) notifications only work that
  way: *Share* → *Add to Home Screen*, open the manager from there, and turn them on in it.
- The messages go through the browser maker's push service (Google's for Chrome, Edge and Android, Mozilla's for
  Firefox, Apple's for Safari). They are encrypted for your browser alone: the push service sees when a message
  comes and how big it is, not what it says. Notifications have no passwords in them.

## Language

The web UI is available in English, German (Deutsch), French (Français) and Dutch (Nederlands). It follows the
browser's preferred languages at first; switch it with the language button on the sign-in page or under *Language* in
the user menu (the choice is remembered in that browser). The texts change where they are: the page is neither
loaded nor drawn again, so what you typed, the sections you opened and where you scrolled to stay as they were. Dates and numbers follow the language, in the browser's own
variant of it where there is one (Swiss German, Canadian French, Belgian Dutch, …). Calendar files come in it too.

It is dark, or light when the system asks for that. *Theme* in the user menu picks *Light* or *Dark* instead, for that
browser (its other tabs follow at once); *As on this device* goes back to the system's choice.

## Automatic updates

Pages that show what changes on their own (the dashboard, the games, a game, the sign-ups, a generation) ask the server
for news every few seconds, the game page every 4 seconds, the list of games every 5. A line above such a page says
when it last did. ↻ updates it now; ⏸ pauses the automatic updates, so that the page only changes when you press ↻
(the choice is kept in that browser, and its other tabs follow). A page in a background tab asks nothing, except that
the game page counts new messages for the tab's title every 20 seconds, and catches up when you look at it again.
Signing out, or leaving the page, ends its updates. Pages without the line do not update by themselves. Apart from
that, only what you start yourself asks the server on its own: the text client and the server console while they are
open, the settings page while an Archipelago version installs, and the game page of a game you play, which tells the
server once a minute that you are looking at it (for *While you were away*).

## API tokens

Scripts and bots (a Discord bot, a status page, a scheduled script) use the same JSON API as the web UI, with a personal
token instead of signing in. *API tokens* in the user menu makes one: a name, the access, and how long it lasts (30 or
90 days, a year, or never). The token is shown once; only a hash of it is stored.

- **Read only** tokens can make `GET` requests only: look up games, slots, progress, the activity feed.
- **Read and change** tokens can do everything their user can do in the web UI, such as starting a game or claiming a
  slot. An administrator's token can do what administrators can.

Send it in the `Authorization` header:

```sh
curl -H "Authorization: Bearer apm_…" https://archipelago.example.com/api/games
curl -X POST -H "Authorization: Bearer apm_…" https://archipelago.example.com/api/games/1/start
curl -H "Authorization: Bearer apm_…" "https://archipelago.example.com/api/games/1/activity?after=0"
```

Tokens cannot make or list tokens, change passwords, sign in or out, link Discord, or add, change or remove user
accounts (an administrator's token can list them). The token page shows when each
token was last used, and from where; *Revoke* ends one at once. Administrators see everyone's tokens there and can
revoke any of them. A token also stops working when it expires or its user is disabled, and goes with its user. A new
password ends a user's tokens as well, in case someone who knew the old one made some: when an administrator sets it,
and when you change your own (unless you untick *Also revoke my API tokens*). The administrators' log names the token
an administrator's change was made with.
