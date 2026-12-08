# Mécaniques de synergie du coach : chaque carte « alimente » (p:X) ou « profite » (w:X) d'une mécanique.
# Lu sur le texte anglais de LorcanaJSON (plus régulier que le français).
import re

_PAREN = re.compile(r"\((?:[^()]|\([^()]*\))*\)")
EX = r"(?:⟳|\{E\})"

def _f(rx, t):
    return re.search(rx, t, re.I) is not None

def mech_tags(text, ty, subtypes, cost):
    t = str(text or "")
    b = _PAREN.sub("", t)          # sans les rappels de règles
    ty = str(ty or "")
    subs = list(subtypes or [])
    G, W = set(), set()
    song = "Song" in subs
    # Chansons et chanteurs
    if song:
        G.add("Song"); W.add("Singer")
    if re.search(r"\bSinger \d", t):
        G.add("Singer"); W.add("Song")
    if _f(r"sings? a song|sang a song|songs? (?:you play )?cost|play a song|for each song|song cards?|whenever you play a song|Sing Together", b) and not song:
        W.add("Song")
    # Objets
    if "Item" in ty:
        G.add("Item")
    if _f(r"\b(?:your|each of your|other|another of your) items?\b|whenever you play an item|items? you (?:play|have)|for each item|an item card|play an item", b):
        W.add("Item")
    # Lieux
    if "Location" in ty:
        G.add("Location"); W.add("Mover")
    if _f(r"\bat a location\b|to a location|while (?:this character is )?(?:here|at a location)|locations? you (?:have|play|control)|whenever you play a location|for each location|move (?:a|one of your|this) character", b):
        W.add("Location")
    if _f(r"\bmove (?:a|one of your|this|chosen|up to \d+) characters?\b|moves? to a location", b):
        G.add("Mover")
    # Actions
    if "Action" in ty:
        G.add("Action")
    if _f(r"whenever you play an action|actions? (?:you play|that aren't songs)|for each action|play an action|an action card|next action", b):
        W.add("Action")
    # Dommages (on blesse, puis on en profite)
    if _f(r"deals? \d+ damage|put \d+ damage counters?|deal damage equal|deals? damage to", b):
        G.add("Damage")
    if _f(r"\bdamaged (?:character|opposing|characters)|characters? with damage|has damage|for each damage|damage counters? on|is damaged", b):
        W.add("Damage")
    # Sacrifice et effets quand un personnage est banni
    if _f(r"banish (?:one of your|another of your|chosen character of yours|a character of yours|one or more of your)", b):
        G.add("Sac")
    if _f(r"(?:when|whenever) (?:this character|one of your (?:other )?characters|another (?:of your )?characters?|a character of yours|this item|one of your items) (?:is|are) banished", b):
        W.add("Sac")
    # Défausse de ses propres cartes / rejouer depuis la défausse
    if _f(r"\byou (?:may )?(?:choose and )?discard\b|discard (?:a|\d+|up to \d+) cards?|discard your hand|put the top \d+ cards? of your deck into your discard", b):
        G.add("Discard")
    if _f(r"from your discard|in your discard|your discard pile", b):
        W.add("Discard")
    # Défausse adverse
    if _f(r"(?:each )?opponents? (?:chooses and )?discards?|opponent chooses and discards", b):
        G.add("OppDiscard")
    if _f(r"whenever (?:an|each) opponent discards|cards? in (?:their|an opponent's) hand|opponent has no cards in (?:their )?hand", b):
        W.add("OppDiscard")
    # Redresser (pour réutiliser les quêtes et capacités qui épuisent)
    if _f(r"\bready (?:chosen|this|another|all|your|up to|them|him|her|that)\b", b):
        G.add("Ready")
    if re.search(EX + r"\s*(?:,|[-–—])", t) or _f(r"whenever this character quests|when this character quests", b):
        W.add("Ready")
    # Épuiser l'adversaire puis punir les personnages épuisés
    if _f(r"\bexert (?:chosen|all|each|up to \d+|another chosen) (?:opposing )?characters?", b):
        G.add("Exert")
    if _f(r"\bexerted (?:opposing )?characters?\b|chosen exerted|challenge (?:a )?ready", b):
        W.add("Exert")
    # Renvoyer ses personnages en main pour rejouer leurs effets d'entrée
    if _f(r"return (?:one of your|another of your|a character of yours|this character|chosen character of yours|your)[^.]{0,40}to (?:your|their owner's|its owner's) hand", b):
        G.add("Bounce")
    if _f(r"when you play this character", b):
        W.add("Bounce")
    # Boost : cartes placées sous les personnages
    if _f(r"\bBoost \d|facedown under", t):
        G.add("Boost")
    if _f(r"cards? under (?:it|them|him|her|this character|one of your|each)|with a card under|card under", b):
        W.add("Boost")
    # Réserve d'encre : accélération pour les grosses cartes
    if _f(r"(?:put|puts|add)[^.]{0,60}\binto (?:your|their) inkwell", b):
        G.add("Ramp")
    if (cost or 0) >= 7 or _f(r"cards? in your inkwell|for each card in your inkwell", b):
        W.add("Ramp")
    # Pioche : main pleine
    if _f(r"\bdraws? (?:a|an|\d+|that many|cards?)\b|\bdraw a card\b", b):
        G.add("Hand")
    if _f(r"for each card in your hand|cards? in your hand|if you have \d+ or more cards in your hand", b):
        W.add("Hand")
    return sorted("p:" + x for x in G) + sorted("w:" + x for x in W)
