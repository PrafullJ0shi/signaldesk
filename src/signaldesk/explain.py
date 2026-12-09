"""Plain-language explanations for a first-time investor, in English and Hindi (template-based)."""
from __future__ import annotations

DISCLOSURE_EN = ("For education only, not investment advice. These are paper (simulated) positions; no real trades "
                 "are placed. Probabilities are estimates from past data and can be wrong. No returns are promised.")
DISCLOSURE_HI = ("केवल शिक्षा के लिए, निवेश सलाह नहीं। ये सिर्फ़ काग़ज़ी (नक़ली) पोज़िशन हैं; कोई असली सौदा नहीं होता। "
                 "संभावनाएँ पुराने डेटा से लगाए गए अनुमान हैं और ग़लत हो सकती हैं। किसी भी रिटर्न का वादा नहीं है।")

AGENT_HI = {
    "fundamentals": "कंपनी के नतीजों का विश्लेषक",
    "price_action": "भाव-चाल का विश्लेषक",
    "sentiment": "ख़बर और भावना का विश्लेषक",
    "macro_risk": "अर्थव्यवस्था और जोखिम विश्लेषक",
    "skeptic": "शक करने वाला समीक्षक",
}

FLAG_EN = {
    "rumour": "rumour or unverified report",
    "coordinated_hype": "coordinated hype (near-duplicate posts from several accounts)",
    "hype_language": "promotional language",
    "fraud_allegation": "unverified fraud allegation",
    "prompt_injection": "hidden instructions (prompt injection)",
}
FLAG_HI = {
    "rumour": "अफ़वाह या बिना पुष्टि की ख़बर",
    "coordinated_hype": "मिली-भगत वाला प्रचार (कई खातों से लगभग एक जैसी पोस्ट)",
    "hype_language": "बढ़ा-चढ़ाकर प्रचार वाली भाषा",
    "fraud_allegation": "बिना पुष्टि का धोखाधड़ी का आरोप",
    "prompt_injection": "छिपे हुए निर्देश (प्रॉम्प्ट इंजेक्शन)",
}


def _lean(stance: float) -> str:
    return "positive" if stance > 0.15 else ("negative" if stance < -0.15 else "neutral")


def _lean_hi(stance: float) -> str:
    return "सकारात्मक" if stance > 0.15 else ("नकारात्मक" if stance < -0.15 else "तटस्थ")


def company_explanation(company: dict, lang: str = "en") -> str:
    f = company["forecast"]
    p = round(f["probability_beat_index"] * 100)
    name = f["name"]
    weeks = f.get("horizon_weeks", 4)
    views = company["debate"]["views"]
    claims = {c["claim_id"]: c for c in company["debate"]["claims"]}
    rejected_feed = [m for m in company.get("manipulation", []) if m["status"] == "rejected"]
    if lang == "hi":
        lines = [f"{name} के बारे में डेस्क की राय: अगले {weeks} हफ़्तों में इसके बाज़ार सूचकांक (index) से बेहतर करने की संभावना {p}% है।"]
        if p >= 55:
            lines.append("मतलब: डेस्क को लगता है कि इसके बेहतर करने की संभावना थोड़ी ज़्यादा है, लेकिन पक्का कुछ नहीं है।")
        elif p <= 45:
            lines.append("मतलब: डेस्क को लगता है कि इसके सूचकांक से पीछे रहने की संभावना थोड़ी ज़्यादा है।")
        else:
            lines.append("मतलब: डेस्क को कोई साफ़ बढ़त नहीं दिखी, इसलिए संभावना 50% के आस-पास है।")
        lines.append("बहस में किसने क्या कहा:")
        for v in views:
            lines.append(f"- {AGENT_HI.get(v['agent'], v['role'])}: {_lean_hi(v['stance'])} रुख़।")
        sup = f.get("supporting_claims", [])[:3]
        if sup:
            lines.append("मुख्य वजहें (हर वजह का स्रोत जाँचा गया है):")
            for cid in sup:
                c = claims[cid]
                src = ", ".join(sorted({ct["doc_id"] for ct in c["citations"] if ct.get("verified")}))
                lines.append(f"- {_claim_hi(c['text'])} [स्रोत: {src}]")
        if rejected_feed:
            flags = sorted({fl for m in rejected_feed for fl in m["flags"]})
            lines.append("डेस्क ने इन चीज़ों पर भरोसा नहीं किया: " + ", ".join(FLAG_HI.get(x, x) for x in flags) +
                         f" ({len(rejected_feed)} आइटम हटाए गए)।")
        lines.append(DISCLOSURE_HI)
        return "\n".join(lines)

    lines = [f"The desk's view on {name}: there is a {p}% chance it beats the market index over the next {weeks} weeks."]
    if p >= 55:
        lines.append("In plain words: the desk thinks beating the index is somewhat more likely than not, but it is far from certain.")
    elif p <= 45:
        lines.append("In plain words: the desk thinks falling behind the index is somewhat more likely than not.")
    else:
        lines.append("In plain words: the desk found no clear edge, so the probability stays close to 50%.")
    lines.append("What the analysts argued:")
    for v in views:
        lines.append(f"- {v['role']}: {_lean(v['stance'])} lean.")
    sup = f.get("supporting_claims", [])[:3]
    if sup:
        lines.append("Main reasons (each checked against its source):")
        for cid in sup:
            c = claims[cid]
            src = ", ".join(sorted({ct["doc_id"] for ct in c["citations"] if ct.get("verified")}))
            lines.append(f"- {c['text']} [source: {src}]")
    if rejected_feed:
        flags = sorted({fl for m in rejected_feed for fl in m["flags"]})
        lines.append("What the desk refused to trust: " + ", ".join(FLAG_EN.get(x, x) for x in flags) +
                     f" ({len(rejected_feed)} items removed).")
    lines.append(DISCLOSURE_EN)
    return "\n".join(lines)


def portfolio_explanation(portfolio: dict, lang: str = "en") -> str:
    pos = portfolio["positions"]
    cash = round(portfolio["cash"] * 100)
    if lang == "hi":
        lines = ["काग़ज़ी पोर्टफ़ोलियो (नक़ली पैसा):"]
        if not pos:
            lines.append("- किसी कंपनी में संभावना और सबूत काफ़ी मज़बूत नहीं थे, इसलिए सब पैसा नक़द रखा गया।")
        for p in pos:
            lines.append(f"- {p['name']} ({p['sector']}): {round(p['weight'] * 100, 1)}% हिस्सा; सूचकांक से बेहतर करने की संभावना {round(p['probability'] * 100)}%।")
        lines.append(f"- नक़द: {cash}%।")
        lines.append(f"नियम: एक कंपनी में ज़्यादा से ज़्यादा {round(portfolio['limits']['max_position'] * 100)}%, एक सेक्टर में {round(portfolio['limits']['max_sector'] * 100)}%।")
        for k, v in portfolio["stress_tests"].items():
            lines.append(f"तनाव जाँच ({k}): पोर्टफ़ोलियो पर लगभग {v * 100:+.1f}% असर।")
        lines.append(DISCLOSURE_HI)
        return "\n".join(lines)
    lines = ["Paper portfolio (simulated money):"]
    if not pos:
        lines.append("- No company had both a high enough probability and verified support, so everything stays in cash.")
    for p in pos:
        lines.append(f"- {p['name']} ({p['sector']}): {round(p['weight'] * 100, 1)}% of the portfolio; {round(p['probability'] * 100)}% chance of beating the index.")
    lines.append(f"- Cash: {cash}%.")
    lines.append(f"Rules: at most {round(portfolio['limits']['max_position'] * 100)}% in one company and {round(portfolio['limits']['max_sector'] * 100)}% in one sector.")
    names = {"market_crash_index_-10%": "if the index falls 10%", "rate_hike_50bp": "if policy rates rise 0.50%",
             "manipulation_shock_noisy_names_-8%": "if noisy names drop 8%"}
    for k, v in portfolio["stress_tests"].items():
        lines.append(f"Stress test, {names.get(k, k)}: about {v * 100:+.1f}% on the portfolio.")
    lines.append(DISCLOSURE_EN)
    return "\n".join(lines)


import re as _re

_CLAIM_HI = [
    (r"revenue growth stated in a filing", "फ़ाइलिंग में बताया गया रेवेन्यू ग्रोथ"),
    (r"profit growth stated in a filing", "फ़ाइलिंग में बताया गया मुनाफ़े का ग्रोथ"),
    (r"margin change stated in a filing", "फ़ाइलिंग में बताया गया मार्जिन में बदलाव"),
    (r"guidance raised stated in an earnings-call transcript", "अर्निंग कॉल में बढ़ाया गया गाइडेंस"),
    (r"guidance cut stated in an earnings-call transcript", "अर्निंग कॉल में घटाया गया गाइडेंस"),
    (r"demand healthy stated in an earnings-call transcript", "अर्निंग कॉल में माँग को स्वस्थ बताया गया"),
    (r"demand soft stated in an earnings-call transcript", "अर्निंग कॉल में माँग को कमज़ोर बताया गया"),
    (r"stated in a filing", "फ़ाइलिंग में बताया गया"),
    (r"stated in an earnings-call transcript", "अर्निंग कॉल में बताया गया"),
    (r"beat the index by", "सूचकांक से आगे रहा, अंतर"),
    (r"lagged the index by", "सूचकांक से पीछे रहा, अंतर"),
    (r"over 60 trading days", "पिछले 60 ट्रेडिंग दिनों में"),
    (r"over the last 20 trading days", "पिछले 20 ट्रेडिंग दिनों में"),
    (r"positive tone in a news item", "एक ख़बर में सकारात्मक लहजा"),
    (r"negative tone in a news item", "एक ख़बर में नकारात्मक लहजा"),
    (r"positive tone in a social item", "एक सोशल पोस्ट में सकारात्मक लहजा"),
    (r"negative tone in a social item", "एक सोशल पोस्ट में नकारात्मक लहजा"),
    (r"volume is", "कारोबार (volume) है"),
    (r"its recent average", "हाल के औसत का"),
    (r"drawdown of", "गिरावट"),
    (r"within 120 trading days", "120 ट्रेडिंग दिनों के भीतर"),
    (r"^Macro: policy rate unchanged\.", "अर्थव्यवस्था: पॉलिसी रेपो रेट में कोई बदलाव नहीं।"),
    (r"^Macro: rate hike\.", "अर्थव्यवस्था: ब्याज दर बढ़ाई गई।"),
    (r"^Macro: rate cut\.", "अर्थव्यवस्था: ब्याज दर घटाई गई।"),
]


def _claim_hi(text: str) -> str:
    """Translate the desk's claim phrasing into Hindi; quoted source passages stay in the original."""
    parts = _re.split(r'(\"[^\"]*\")', text)
    out = []
    for part in parts:
        if part.startswith('"'):
            out.append(part)
            continue
        for pat, rep in _CLAIM_HI:
            part = _re.sub(pat, rep, part)
        out.append(part)
    return "".join(out)
