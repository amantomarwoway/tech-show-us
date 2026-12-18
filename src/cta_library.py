"""
Spoken calls to action — the lines that turn viewers into subscribers, likes, shares and full watch-time. They are written
once, here, in plain spoken English and ROTATED, because the same sentence in every video sounds like a machine and is
ignored. Where they go:

  LONG video  - OPENING   right after the hook: "stay until the end" (gives a reason to keep watching: retention)
              - MIDDLE    at a scene change ~40% in: a short like + comment ask (engagement signal while attention is high)
              - END       the closing: subscribe + like + share + when the next part arrives (the conversion moment).
                          Five variants e0..e4; WHICH ONE is used is chosen by the learning loop (src/strategy.py), by
                          subscribers gained per 1,000 views.
  SHORT       - a spoken closing line (follow / full story on the channel / share), rotated, plus the on-screen banner.
Placeholders: {next} = the next part's number, {when} = "this Friday night".
"""
import hashlib

ANCHOR_INTRO = (
    "This is a soft-spoken scary story, best heard with headphones, so settle in.",
    "Welcome to a soft-spoken ASMR scary story. Headphones on, lights low.",
    "This is tonight's scary story to fall asleep to, soft-spoken, so get comfortable and listen closely.",
    "A soft-spoken creepy story for the night, best with headphones, so stay with me.",
)
OPENING = (
    "Stay until the very end of this one, because the last detail changes everything.",
    "Watch all the way to the end. What happens in the final minute is the reason I'm telling you this.",
    "Don't leave early. There's one thing near the end that I need you to catch.",
    "Keep watching. By the end of this, you'll understand why I still check the locks twice.",
)
MIDDLE = (
    "If this is already giving you chills, hit the like button, and tell me in the comments who you trust so far.",
    "Quick pause. If you're enjoying this, a like genuinely helps this story reach more people. Now, back to it.",
    "Before it gets worse, drop a like if you're still with me, and tell me in the comments where you're watching from.",
    "If your heart's racing, that's the like button. And if you've already got a theory, put it in the comments.",
)
END = {
    "e0": "If you made it this far, subscribe so you don't miss part {next}. Like the video if it got to you, and share it with someone who loves scary stories. Part {next} arrives {when}.",
    "e1": "That's where I'll leave it for now. Subscribe and turn on the bell, so part {next} finds you {when}. And if you've got a theory, put it in the comments. I read every one.",
    "e2": "Thank you for staying until the end. Like, subscribe, and send this to the one friend who should never watch it alone. Part {next} comes {when}.",
    "e3": "So who do you think was lying? Tell me in the comments. Then subscribe, because part {next} answers it, {when}.",
    "e4": "Subscribe, share this with a friend who loves horror, and I'll see you {when} for part {next}.",
}
FINALE_END = {
    "e0": "And that is where this story ends. If it stayed with you, like the video and subscribe, and tell me in the comments what scares you the most. I'll build the next story around it.",
    "e1": "That was the end of the story. Subscribe so you don't miss the next one, and share this with someone who loves stories like this.",
    "e2": "Thank you for staying until the very end. Like, subscribe, and tell me in the comments which part got to you the most.",
    "e3": "So what would you have done? Tell me in the comments. And subscribe, because the next story is already waiting.",
    "e4": "Subscribe for the next story, and send this one to a friend who loves a good scare.",
}
SHORT_END = (
    "Follow for part {next}. The full story is on our channel.",
    "Watch the full story on our channel, and subscribe so you don't miss part {next}.",
    "Like this if you want the next scene, and follow for more.",
    "Share this with someone who would never watch alone. The full story is on our channel.",
)
SHORT_END_FINALE = (
    "The full story is on our channel. Follow for the next one.",
    "Like this, and follow for the next story.",
)
END_VARIANTS = tuple(END)


def _pick(options, seed: str):
    """A deterministic choice from `options` for this seed (the same part always gets the same line; different parts differ)."""
    return options[int(hashlib.sha1(str(seed).encode()).hexdigest(), 16) % len(options)]


def anchor_text(seed: str) -> str:
    """The one spoken line, right after the two hook beats, that says what this is in the words the audience searches for
    ("scary story", "soft-spoken", "headphones", "to fall asleep to") — YouTube indexes the spoken transcript."""
    return _pick(ANCHOR_INTRO, f"anchor|{seed}")


def opening_text(seed: str) -> str:
    return _pick(OPENING, f"open|{seed}")


def middle_text(seed: str) -> str:
    return _pick(MIDDLE, f"mid|{seed}")


def end_text(variant: str, *, finale: bool, part_no: int, when: str) -> str:
    """The closing call to action. `when` is a phrase like "this Friday night" ("next week" when unknown)."""
    table = FINALE_END if finale else END
    text = table.get(variant) or table["e0"]
    return text.format(next=part_no + 1, when=when or "next week")


def short_text(seed: str, *, finale: bool, part_no: int) -> str:
    return _pick(SHORT_END_FINALE if finale else SHORT_END, f"short|{seed}").format(next=part_no + 1)
