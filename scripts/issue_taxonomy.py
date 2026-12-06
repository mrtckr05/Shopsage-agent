"""Fixed list of product problems that shoppers commonly want to avoid.

Each issue has a tag (used in the database and by the assistant's tools), a
human-readable label, a description, and regex patterns that detect the
complaint in the text of a critical (<= 3 star) review.

This keyword matcher is the baseline. It can later be replaced by LLM-based
extraction without changing the database layout.
"""

import re

ISSUES = [
    ("battery_life", "Short battery life",
     "Battery drains fast or does not hold a charge.",
     [r"battery (life|drain|die|dies|died|doesn'?t last|does not last|won'?t hold|only last)",
      r"(doesn'?t|does not|won'?t|wouldn'?t|not) hold(ing)? (a |its )?charge",
      r"battery .{0,25}(terrible|awful|poor|short|bad|weak)"]),
    ("charging", "Charging problems",
     "Does not charge, charges slowly, or the charging port fails.",
     [r"(won'?t|doesn'?t|does not|didn'?t|not|stopped|quit) charg",
      r"charging port", r"charg\w* (very |really |too |so )?slow"]),
    ("connectivity", "Connection drops",
     "Bluetooth, Wi-Fi or signal disconnects, drops, or fails to pair.",
     [r"disconnect", r"(keeps?|kept) (dropping|cutting out)", r"cuts? (in and )?out",
      r"(won'?t|doesn'?t|does not|didn'?t|wouldn'?t|can'?t|cannot|unable to) (pair|connect|sync)",
      r"(los(es|t|ing)|drops?|dropped|dropping) (the )?(connection|signal)",
      r"(connection|connectivity|pairing|bluetooth|wi-?fi) (issue|problem|drop)"]),
    ("durability", "Breaks or stops working early",
     "Stopped working, broke, or fell apart after a short time.",
     [r"(stopped|quit|stops|no longer) work", r"(died|failed|broke|dead) (after|within|in (less|under))",
      r"(fell|falling|came|coming) apart", r"only lasted", r"lasted (only |just |about |less than )?\w+ (day|week|month)",
      r"\bbroke\b", r"\bcracked\b"]),
    ("defective_on_arrival", "Defective on arrival",
     "Arrived broken, damaged, or never worked.",
     [r"defective", r"dead on arrival", r"\bdoa\b", r"never worked",
      r"(arrived|came|received) (broken|damaged|cracked|dead)",
      r"(didn'?t|did not|doesn'?t|does not) work (out of the box|at all|right out)"]),
    ("sound_quality", "Poor sound quality",
     "Tinny, muffled, distorted, or noisy audio.",
     [r"sound (quality )?(is|was|are|were)? ?(very |really |pretty |just )?(poor|bad|terrible|awful|horrible|muffled|tinny)",
      r"\btinny\b", r"muffled", r"\bstatic\b", r"crackl", r"distort", r"no bass", r"\bhiss", r"buzzing"]),
    ("microphone", "Poor microphone",
     "People cannot hear the user clearly on calls.",
     [r"(mic|microphone) .{0,30}(bad|terrible|poor|awful|horrible|useless|muffled|doesn'?t work|not work)",
      r"(can'?t|couldn'?t|cannot|could not|can barely|hard to) hear me"]),
    ("comfort_fit", "Uncomfortable or poor fit",
     "Uncomfortable to wear or use, falls out, or does not fit.",
     [r"uncomfortable", r"hurts? (my )?(ear|head|wrist|hand)", r"(fall|falls|fell|falling) (out|off)",
      r"(doesn'?t|does not|didn'?t|did not|won'?t) fit", r"too (tight|small|big|large|loose|heavy|bulky)", r"poor fit"]),
    ("overheating", "Overheats",
     "Gets very hot during use or charging.",
     [r"overheat", r"(gets?|got|runs?|ran|becomes?|became) (very |really |too |so |extremely )?hot", r"burn(ed|t|ing) (smell|my)"]),
    ("noise", "Noisy operation",
     "Loud fan, hum, or coil whine.",
     [r"(loud|noisy) fan", r"fan (noise|is loud)", r"coil whine", r"\bhumming\b", r"(very|really|too|so) (loud|noisy)"]),
    ("compatibility", "Compatibility problems",
     "Does not work with the device or system it should support.",
     [r"not compatible", r"incompatible", r"(doesn'?t|does not|didn'?t|did not|won'?t|will not) work with",
      r"(not|isn'?t|wasn'?t) recogni[sz]ed", r"(doesn'?t|does not|won'?t) recogni[sz]e"]),
    ("display", "Display problems",
     "Dead pixels, flicker, lines, or poor picture quality.",
     [r"dead pixel", r"flicker", r"lines? (on|across|through) the screen", r"backlight (bleed|issue|problem)",
      r"(picture|image|screen|display) (quality )?(is|was)? ?(very |really )?(blurry|poor|bad|terrible|awful|grainy|dim)"]),
    ("software", "Buggy software or app",
     "Freezes, crashes, lags, or has a poor companion app.",
     [r"\bbuggy\b", r"\bglitch", r"\bfreez", r"\bcrash", r"\blaggy\b", r"\blags?\b",
      r"(app|software|firmware) .{0,25}(terrible|awful|useless|bad|horrible|issue|problem|bug)"]),
    ("build_quality", "Cheap build quality",
     "Feels cheap, flimsy, or poorly made.",
     [r"cheap(ly)? (made|plastic|feel|material|built|construction)", r"feels? (very |really |so )?cheap",
      r"flimsy", r"poorly (made|built|constructed)", r"(poor|low|bad) (build )?quality"]),
    ("misleading", "Not as described",
     "Differs from the listing, or appears fake or counterfeit.",
     [r"not as (described|advertised|pictured|shown)", r"misleading", r"false advertis",
      r"\bfake\b", r"counterfeit", r"knock-? ?off"]),
    ("missing_or_used", "Missing parts or used item",
     "Arrived with parts missing or looked previously used.",
     [r"missing (a |the |some )?(part|piece|cable|cord|screw|charger|remote|manual|accessor)",
      r"(was|were|clearly|obviously|looked|appeared|been) (previously )?(used|opened|returned)", r"not (brand )?new"]),
    ("customer_service", "Poor customer service",
     "Seller or maker was unhelpful with support, refunds, or warranty.",
     [r"customer (service|support) .{0,30}(terrible|awful|useless|bad|horrible|poor|no help|not help|never|won'?t|refus)",
      r"no (response|reply) from", r"(refus\w+|won'?t|wouldn'?t|would not) (to )?(refund|replace|honor)",
      r"warranty .{0,30}(useless|worthless|refus|won'?t|not honor|denied)"]),
    ("slow_performance", "Slow performance",
     "Slow speed, transfer rate, or response.",
     [r"(very|really|too|so|extremely|painfully) slow", r"slow (speed|transfer|performance|response|to respond)", r"sluggish"]),
]

_COMPILED = [(tag, [re.compile(p, re.IGNORECASE) for p in patterns]) for tag, _, _, patterns in ISSUES]


def match_issues(text: str) -> list[str]:
    """Return the tags of all issues mentioned in text."""
    return [tag for tag, patterns in _COMPILED if any(p.search(text) for p in patterns)]
