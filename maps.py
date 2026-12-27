"""Google Maps: "directions to Union Station by transit", "how long does it take to drive to Kitchener", "maps ramen".

Only builds the links Google documents, so there is no key and nothing is read back:
https://developers.google.com/maps/documentation/urls/get-started
"""
import re
from urllib.parse import urlencode

import actions

MODES = ["driving", "transit", "walking", "bicycling"]
NAMED = {"transit": "transit", "public transit": "transit", "ttc": "transit", "bus": "transit", "train": "transit",
         "go train": "transit", "subway": "transit", "streetcar": "transit",
         "car": "driving", "driving": "driving", "drive": "driving", "walking": "walking", "walk": "walking",
         "foot": "walking", "bike": "bicycling", "biking": "bicycling", "bicycle": "bicycling", "cycling": "bicycling",
         "cycle": "bicycling"}
_ways = "|".join(sorted(NAMED, key=len, reverse=True))

POLITE = re.compile(r"^(?:(?:please|can you|could you)\s+)+", re.I)
# What may follow the place, in any order
BY = re.compile(rf"\s+(?:(?:by|on|via|using|taking|with)\s+(?:the\s+|a\s+|my\s+)?(?P<by>{_ways})|"
                rf"(?P<ing>driving|walking|biking|cycling)|if i (?:take (?:the )?)?(?P<if>{_ways}))$", re.I)
EXTRA = re.compile(r"\s+(?:right now|now|from here|please|(?:on|in|with) (?:google )?maps)$", re.I)
TO = r"(?P<rest>(?:to|from)\s+.+|home(?:\s+from\s+.+)?)"
GO = rf"(?P<go>get|go|travel|{_ways})"
ROUTES = [re.compile(p, re.I) for p in (
    rf"(?:(?:get|give|show)\s+(?:me\s+)?)?(?:the\s+)?(?:(?P<go>{_ways})\s+)?directions\s+{TO}",
    rf"navigate\s+{TO}",
    rf"how (?:long|far)\s+(?:(?:does|would|will|do|is|did)\s+)?(?:it\s+)?(?:(?:going to|gonna)\s+)?(?:take\s+)?(?:me\s+)?"
    rf"(?:to\s+)?{GO}\s+{TO}",
    rf"how (?:long|far)\s+is\s+(?:the|a)\s+{GO}\s+{TO}",
    r"how (?:long|far)\s+(?:is it\s+)?(?P<rest>(?:from\s+.+\s+)?to\s+(?!do\b|be\b|cook\b|get\b|make\b).+)")]
# Could be about anything, such as "how do I get to settings", so it needs a way to travel too. Haiku takes the rest
VAGUE = re.compile(rf"how\s+(?:do|can|would|should)\s+i\s+{GO}\s+{TO}", re.I)
FIND = [re.compile(p, re.I) for p in (
    r"(?:open\s+|search\s+)?(?:google\s+maps?|maps)(?:\s+(?:for|of))?\s+(?P<place>.+)",
    r"(?:show me\s+|open\s+)?(?:a\s+|the\s+)?map\s+of\s+(?P<place>.+)",
    r"(?:show(?: me)?|find|look up|search(?: for)?|open)\s+(?P<place>.+?)\s+(?:on|in)\s+(?:the\s+)?(?:google\s+)?maps?")]
# "ramen google maps". Not "close google maps" or "my google maps", which are about the site
AFTER = re.compile(r"(?!(?:open|close|quit|exit|show|hide|go|switch|pull|bring|move|put|snap|pin|unpin|minimi[sz]e|maximi[sz]e|"
                   r"reload|refresh|bookmark|save|add|launch|start|new|my|the|a|this|that|what|whats|what's|why|how|is|does|"
                   r"use|uninstall|install|google|search|ask|tell|fix|remind)\b)(?P<place>.+?),?\s+google\s+maps?", re.I)
COPIED = re.compile(r"(?:this|that|it|what i copied)|(?:this|that|the)(?: copied)? (?:address|place|location)", re.I)
# The link can't take a time, and Haiku knows to leave it out
TIMED = re.compile(r"\b(?:by|at|before|after|around)\s+(?:\d|noon|midnight)|\b(?:tomorrow|tonight|today|leaving|arriving|"
                   r"(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b", re.I)


def _call(place, directions, origin=None, mode=None):
    copied = lambda p: actions.CLIPBOARD if p and COPIED.fullmatch(p) else p
    return "open_maps", {"place": copied(place), "directions": directions, "origin": copied(origin), "mode": mode}


def _route(rest, mode):
    """The call for "to B", "to B from A", "from A to B" or "home", else None."""
    m = re.fullmatch(r"from\s+(?P<a>.+?)\s+to\s+(?P<b>.+)", rest, re.I) or \
        re.fullmatch(r"(?:to\s+)?(?P<b>.+?)(?:\s+from\s+(?P<a>.+))?", rest, re.I)
    if not m or re.match(r"from\b", m["b"], re.I) or TIMED.search(rest):
        return None
    return _call(m["b"], True, m["a"], mode)


def _tidy(text):
    return POLITE.sub("", re.sub(r"[.!?\s]+$", "", " ".join(text.split())))


def phrase(text):
    """(tool, input) for a request that is plainly about a route or a map, else None."""
    text = _tidy(text)
    said, mode = text, None
    while True:
        by, extra = BY.search(text), EXTRA.search(text)
        if by and not mode:
            mode, text = NAMED[(by["by"] or by["ing"] or by["if"]).lower()], text[:by.start()]
        elif extra:
            text = text[:extra.start()]
        else:
            break
    for pattern in [*ROUTES, VAGUE]:
        m = pattern.fullmatch(text)
        if m:
            way = mode or NAMED.get((m.groupdict().get("go") or "").lower())
            home = m["rest"].lower().startswith("home")
            return _route(m["rest"], way) if pattern is not VAGUE or way or home else None
    for pattern in FIND:
        m = pattern.fullmatch(said)
        if m and m["place"].lower() not in ("app", "website", "site"):
            place = m["place"]
            if re.match(r"(?:to|from)\s|(?:\w+\s+)?directions\s", place, re.I):     # "maps to Union Station"
                return phrase(place if "directions" in place.lower() else "directions " + place)
            return _call(place, False)
    m = AFTER.fullmatch(said)
    return _call(m["place"], False) if m else None


def after_shortcut(text):
    """(the request in words, its call) for what is typed after "maps ": a route if it reads like one, else a place.
    The call is None for a route with a time, which Haiku takes."""
    text = _tidy(text)
    call = phrase(text)
    if call:
        return text, call
    vague = VAGUE.fullmatch(text)       # here it can only be about a place
    route = vague["rest"] if vague else text
    if re.match(r"(?:to|from)\s", route, re.I) or BY.search(route):
        words = "directions " + (route if re.match(r"(?:to|from|home)\b", route, re.I) else "to " + route)
        return words, phrase(words)
    if any(p.match(text) for p in ROUTES):
        return text, None
    return "maps " + text, _call(text, False)


def title(args):
    """The row that says what Enter does."""
    copied = lambda p: "what you copied" if p == actions.CLIPBOARD else p
    if not args["directions"]:
        return f"Find {copied(args['place'])} on Google Maps"
    start = f" from {copied(args['origin'])}" if args["origin"] else ""
    return f"Directions to {copied(args['place'])}{start}"


def open_maps(place, directions=True, origin=None, mode=None):
    """Open Google Maps at a place, or with directions to it. Without an origin, Google starts from where you are."""
    place = (place or "").strip()
    if place.lower() in ("", "here", "there"):
        return actions.Result("Where to?", ["Say the place, or copy an address and say “directions to this”"], ok=False)
    if not directions:
        return actions.open_url("https://www.google.com/maps/search/?" + urlencode({"api": 1, "query": place}))
    query = {"api": 1, "destination": place}
    if origin and origin.strip().lower() not in ("here", "my location", "current location"):
        query["origin"] = origin.strip()
    if mode in MODES:
        query["travelmode"] = mode
    return actions.open_url("https://www.google.com/maps/dir/?" + urlencode(query))
