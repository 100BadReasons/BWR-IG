"""The mechanical half of a bwr-ig-comment draft check. Local text only: no network, no account.

`./ig.sh comment-check "<comment>" [--reply]` prints what's wrong and exits 1, or prints "ok".
Whether the comment is any good is still the skill's judgement; this only catches the rules a
machine can see.
"""
import re

MAX_WORDS = 20
MAX_CHARS = 150
ALLOWED_EMOJI = {"\U0001F5A4"}  # black heart, and only on its own

# Phrases that make a comment read like a bot, a brand, or everyone else under the post.
GENERIC = [
    "love this", "love it", "so good", "obsessed", "goals", "need this", "need these", "slay",
    "stunning", "amazing", "gorgeous", "beautiful", "awesome", "so cool", "great post", "nice post",
    "great shot", "nice shot", "vibes", "this is everything", "yes queen", "is fire", "so fire", "straight fire", "insane",
    "incredible", "absolutely", "literally", "keep it up", "keep going", "well done", "congrats",
    "congratulations",
]
HEDGES = ["maybe", "might", "kind of", "kinda", "sort of", "i think", "we think", "we believe", "perhaps"]
SELF_PROMO = [
    "check out", "our page", "our profile", "our account", "our store", "our site", "our shop",
    "link in bio", "follow us", "follow back", "collab", "dm us for", "shop now", "use code",
    "badwithoutreason.com",
]
THIRD_PERSON = ["bad without reason", "bwr "]
OFF_LIMITS = {
    "wolf & badger": "Wolf & Badger is no longer a stockist",
    "wolf and badger": "Wolf & Badger is no longer a stockist",
}
REPLY_ONLY = {"gold": "hold H7 (gold) is open: don't say what we do in gold"}

_EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐❤️]")


def _has(text, phrase):
    return re.search(r"(?<![\w])" + re.escape(phrase) + r"(?![\w])", text) is not None


def check(comment, reply=False):
    """Return a list of problems (empty when the comment passes)."""
    problems = []
    text = comment.strip()
    low = text.lower()
    if not text:
        return ["empty"]

    words = len(text.split())
    if words > MAX_WORDS:
        problems.append(f"{words} words: keep it to {MAX_WORDS} or fewer")
    if len(text) > MAX_CHARS:
        problems.append(f"{len(text)} characters: keep it under {MAX_CHARS}")

    emoji = set(_EMOJI.findall(text)) - {"️"}
    if emoji - ALLOWED_EMOJI:
        problems.append("emoji: none, or a single 🖤 on its own")
    elif emoji and text != "\U0001F5A4":
        problems.append("🖤 goes on its own, not after words")

    if "!" in text:
        problems.append("exclamation mark: say it flat")
    if "..." in text or "…" in text:
        problems.append("ellipsis")
    if "#" in text:
        problems.append("hashtag")
    if "@" in text and not reply:
        problems.append("@mention: don't tag anyone under someone else's post")
    if re.search(r"https?://|www\.", low):
        problems.append("link")

    letters = re.sub(r"@\w+|\bDM\b", "", text)
    if any(c.isupper() for c in letters):
        problems.append("capitals: lowercase, except handles and DM")

    for p in GENERIC:
        if _has(low, p):
            problems.append(f"generic: '{p}'")
    for p in HEDGES:
        if _has(low, p):
            problems.append(f"hedge: '{p}'")
    if not reply:
        for p in SELF_PROMO:
            if _has(low, p.strip()):
                problems.append(f"self-promo on someone else's post: '{p.strip()}'")
    for p in THIRD_PERSON:
        if _has(low, p.strip()):
            problems.append(f"third person: '{p.strip()}' (say we or I)")
    for p, why in list(OFF_LIMITS.items()) + (list(REPLY_ONLY.items()) if reply else []):
        if _has(low, p):
            problems.append(f"'{p}': {why}")
    return problems


def main(comment, reply=False):
    problems = check(comment, reply=reply)
    if not problems:
        print("ok")
        return 0
    for p in problems:
        print(f"  ! {p}")
    return 1
