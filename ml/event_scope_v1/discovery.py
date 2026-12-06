"""event-discovery/4: deterministic event × company matching by observed channels.

Specific channels come from the event scope: the company's registered main
activity lies inside an affected activity, or a material share of its external
payments goes to (or comes from) an affected sector. Economy-wide channels are
the bank products for rate decisions, the workforce for wage rules and reported
trade countries. Every channel carries the event facts and the profile features
it rests on; nothing here decides applicability — Semantic does.
"""

import hashlib
import json
import re

from . import okved

VERSION = "event-discovery/4"
ACTIVE = {"1", "1.0"}
FINANCING_PRODUCTS = (
    "CL_PRODUCT_LOA_MARK",
    "CL_PRODUCT_LEA_MARK",
    "CL_PRODUCT_DEP_MARK",
    "FACTORING_MARK",
)
WORKFORCE = ("AMOUNT_WORKERS_FNS_GRADATION", "AMOUNT_WORKERS_SPARK_GRADATION")
POSITIVE_WORKFORCE = {"16-100", "101-250", "Более 251"}
RATE = re.compile(
    r"\bключев\w*\s+ставк|\bпроцентн\w*\s+ставк|\bставк\w*\s+по\s+кредит",
    re.IGNORECASE,
)
WAGE_RULE = re.compile(
    r"\bмрот\b|\bминимальн\w*\s+размер\w*\s+оплат\w*|\bстраховы\w*\s+взнос\w*|\bндфл\b",
    re.IGNORECASE,
)
# Economy-wide channels apply to the Russian portfolio only when the measure is
# Russian: a Turkish or US rate decision is not a financing channel here.
DOMESTIC = re.compile(
    r"\bросси|\bрф\b|банк\w*\s+россии|\bцб\s+рф|госдум|правительств\w*\s+рф",
    re.IGNORECASE,
)
FOREIGN = re.compile(
    r"\b(?:фрс|ецб|сша|ес\b|еврозон|турц|кита|казахстан|беларус|узбекистан|"
    r"британ|англи|япон|инди[яиюей]\b|индийск|бразил|герман|франц|швейцар|иран|"
    r"арм[её]н|кыргыз|киргиз|европ|евросоюз)",
    re.IGNORECASE,
)
TRADE = re.compile(
    r"\b(?:импорт|экспорт|пошлин|тариф|санкц|ввоз|вывоз|тамож|квот)", re.IGNORECASE
)
# A geography item naming a Russian subject or municipality makes a measure
# regional; the profile only knows the registration region, never operations.
REGIONAL = re.compile(
    r"област|\bкра[йяюе]\b|республик|автономн|\bокруг|\bг\.\s|город|район|муниципал",
    re.IGNORECASE,
)
# Payment channel: share of all external flows of that direction (unknown
# sectors included in the denominator), and more than one counterparty unless
# the share alone is dominant.
PAYMENT_SHARE = 0.15
PAYMENT_DOMINANT = 0.30
# A matched audience above this share of the portfolio is treated like a
# macro event in quotas, whatever channel produced it.
BROAD_SHARE = 0.5
SPECIFIC = ("activity", "counterparty", "trade")
MACRO = ("financing", "workforce")


def fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def fact_ids(news_id, event):
    suffix = event["event_id"].split(":")[-1]
    return [f"news:{news_id}:{suffix}:fact:{i}" for i in range(len(event["facts"]))]


def payment_sectors(profile):
    """Honest sector shares: amount over all external flows of the direction.

    `sector_exposures` in the profile divides by confirmed-external flows only,
    so a single counterparty can look like 100%.
    `candidate_external_*` keeps unknown-group flows in the denominator.
    """
    rows = []
    for direction in ("incoming", "outgoing"):
        data = (profile.get("derived", {}).get("payments") or {}).get(direction)
        if not data:
            continue
        total = (data.get("candidate_external_denominators") or {}).get("amount") or 0
        if total <= 0:
            continue
        known = data.get("candidate_external_known_sector_amount_share")
        for row in data.get("candidate_external_sector_exposures") or []:
            code = row.get("division", "")
            if not re.fullmatch(r"\d{2}", code) or not 0 < row["amount"] <= total:
                continue
            rows.append(
                {
                    "direction": direction,
                    "division": code,
                    "share": row["amount"] / total,
                    "counterparties": row["counterparties"],
                    "known_sector_coverage": known,
                }
            )
    return rows


def material(row):
    return row["share"] >= PAYMENT_DOMINANT or (
        row["share"] >= PAYMENT_SHARE and row["counterparties"] >= 2
    )


def _feature(uid, path):
    return f"profile:{uid}:{path}"


def _activity(uid, code, scope, refs):
    best = None
    for entry in scope["affected"] if scope else []:
        rel = okved.relation(entry["okved"], code)
        if rel is None or (rel == "covers" and okved.depth(code) < 2):
            continue
        rank = (rel == "within", okved.depth(entry["okved"]))
        if best is None or rank > best[0]:
            best = (
                rank,
                {
                    "kind": "activity",
                    "affected_okved": entry["okved"],
                    "registered_okved": code,
                    "relation": rel,
                    "depth": okved.depth(entry["okved"]),
                    "role": entry["role"],
                    "channel": entry["channel"],
                    "mechanism": entry["mechanism"],
                    "event_fact_ids": [refs[i] for i in entry["fact_ids"]],
                    "feature_refs": [
                        _feature(uid, "raw.MAINOKVED_CODE"),
                        _feature(uid, "raw.MAINOKVED_NAME"),
                    ],
                },
            )
    return best[1] if best else None


def _counterparty(uid, profile, scope, refs, own_division):
    best = None
    affected = {}
    for entry in scope["affected"] if scope else []:
        affected.setdefault(entry["okved"][:2], entry)
    for row in payment_sectors(profile):
        entry = affected.get(row["division"])
        if entry is None or row["division"] == own_division or not material(row):
            continue
        if best is None or row["share"] > best["share"]:
            depth = okved.depth(entry["okved"])
            best = {
                "kind": "counterparty",
                # Payments are classified by OKVED division only: a 46.71 event
                # and a 46.90 event reach the same counterparties.
                "precision": "division",
                "affected_depth": depth,
                "unconfirmed": ["counterparty_activity_within_division"]
                if depth > 1
                else [],
                "direction": row["direction"],
                "counterparty_side": "buyers"
                if row["direction"] == "incoming"
                else "suppliers",
                "division": row["division"],
                "share": round(row["share"], 4),
                "counterparties": row["counterparties"],
                "known_sector_coverage": row["known_sector_coverage"],
                "affected_okved": entry["okved"],
                "role": entry["role"],
                "channel": entry["channel"],
                "mechanism": entry["mechanism"],
                "event_fact_ids": [refs[i] for i in entry["fact_ids"]],
                "feature_refs": [_feature(uid, "derived.payments")],
            }
    return best


def domestic(event):
    """The measure is Russian: jurisdiction or a fact names Russia, nothing foreign."""
    scope = " ".join([event["jurisdiction"], event["subject"]])
    quotes = " ".join(fact["quote"] for fact in event["facts"])
    if FOREIGN.search(scope) or (FOREIGN.search(quotes) and not DOMESTIC.search(scope)):
        return False
    return bool(DOMESTIC.search(scope) or DOMESTIC.search(quotes))


def macro_kinds(event):
    """Economy-wide channels an event opens, from its type and exact facts."""
    quotes = [fact["quote"] for fact in event["facts"]]
    kinds = {}
    if not domestic(event):
        return kinds
    rate = [i for i, q in enumerate(quotes) if RATE.search(q)]
    if event["event_type"] == "key_rate" or rate:
        kinds["financing"] = rate or list(range(len(quotes)))
    wage = [i for i, q in enumerate(quotes) if WAGE_RULE.search(q)]
    if event["event_type"] == "labour_market" or (
        wage and event["event_type"] in ("regulation", "labour_market")
    ):
        kinds["workforce"] = wage or list(range(len(quotes)))
    return kinds


def _macro(uid, profile, event, refs, kinds):
    raw = profile["raw"]
    channels = []
    if "financing" in kinds:
        products = [f for f in FINANCING_PRODUCTS if raw.get(f) in ACTIVE]
        if products:
            channels.append(
                {
                    "kind": "financing",
                    "products": products,
                    "event_fact_ids": [refs[i] for i in kinds["financing"]],
                    "feature_refs": [_feature(uid, "raw." + f) for f in products],
                }
            )
    if "workforce" in kinds:
        fields = [f for f in WORKFORCE if raw.get(f, "").strip() in POSITIVE_WORKFORCE]
        if fields:
            channels.append(
                {
                    "kind": "workforce",
                    "gradation": raw[fields[0]].strip(),
                    "event_fact_ids": [refs[i] for i in kinds["workforce"]],
                    "feature_refs": [_feature(uid, "raw." + f) for f in fields]
                    + ([_feature(uid, "raw.REGION")] if raw.get("REGION") else []),
                }
            )
    return channels


def _trade(uid, profile, event, refs):
    raw = profile["raw"]
    if raw.get("FTS_FLAG") not in ACTIVE:
        return None
    countries = profile["derived"]["fts"]["reported_countries"]
    for i, fact in enumerate(event["facts"]):
        quote = fact["quote"]
        # The fact itself must be about trade, whatever the event type: a
        # delegation visiting an exhibition is not a trade channel.
        if not TRADE.search(quote):
            continue
        for country in countries:
            if country and re.search(
                rf"(?<!\w){re.escape(country[:-1] if len(country) > 4 else country)}\w*",
                quote,
                re.IGNORECASE,
            ):
                return {
                    "kind": "trade",
                    "country": country,
                    "event_fact_ids": [refs[i]],
                    "feature_refs": [
                        _feature(uid, "raw.FTS_FLAG"),
                        _feature(uid, "raw.FTS_COUNTRY_NAME"),
                    ],
                }
    return None


GENERIC_PLACE = {
    "г",
    "город",
    "республика",
    "область",
    "край",
    "автономный",
    "автономная",
    "округ",
    "федерального",
    "значения",
}


def _stems(text):
    """Distinctive words of a place, by five-letter stem: Татарстан, not Республика."""
    return [
        w[:5]
        for w in re.findall(r"[а-яёa-z]+", text.casefold())
        if w not in GENERIC_PLACE and len(w) > 1
    ]


def _stem(text):
    stems = _stems(text)
    return stems[0] if stems else ""


NATIONAL = re.compile(
    r"^\s*(?:вся\s+)?(?:росси\w*|рф|российская\s+федерация|по\s+всей\s+стране)\s*$",
    re.IGNORECASE,
)
SUPRANATIONAL = re.compile(r"\b(?:ЕАЭС|СНГ|ЕС|ЕврАзЭС|БРИКС|ШОС)\b")
PLACE_NAME = re.compile(r"\b[А-ЯЁ][а-яё]{2,}")


def regional_items(scope, known_regions=()):
    """Sub-national Russian places named by the scope.

    A named place that is neither the whole country, a foreign country nor a
    supranational union is regional: a bare city ("Казань") counts as much as
    "Республика Татарстан". Unknown names err on the side of "regional", which
    only asks for confirmation, never grants a match.
    """
    known = set(known_regions) - {""}
    return [
        item
        for item in (scope or {}).get("geography") or []
        if not FOREIGN.search(item)
        and not NATIONAL.match(item)
        and not SUPRANATIONAL.search(item)
        and (
            REGIONAL.search(item)
            or known.intersection(_stems(item))
            or PLACE_NAME.search(item)
        )
    ]


def geography(scope, profile, known_regions=()):
    """registration_region_match, unconfirmed or None for a non-regional event."""
    items = regional_items(scope, known_regions)
    if not items:
        return None
    key = _stem(profile["raw"].get("REGION", ""))
    if key and any(key in _stems(item) for item in items):
        return "registration_region_match"
    return "unconfirmed"


def channels_for(news_id, event, scope, profile, known_regions=()):
    """All observed channels for one pair, specific ones first."""
    uid = profile["company_id"]
    if (
        event["status"] == "insufficient_data"
        or profile["raw"].get("SYNTHETIC_U") != uid
        or profile["quality"]["raw_id_conflict"]
    ):
        return []
    refs = fact_ids(news_id, event)
    code = profile["raw"].get("MAINOKVED_CODE", "").strip()
    found = []
    place = geography(scope, profile, known_regions)
    if activity := _activity(uid, code, scope, refs):
        found.append({**activity, "geography": place})
    if counterparty := _counterparty(uid, profile, scope, refs, code[:2]):
        found.append({**counterparty, "geography": place})
    if trade := _trade(uid, profile, event, refs):
        found.append(trade)
    found.extend(_macro(uid, profile, event, refs, macro_kinds(event)))
    return found


MODALITY = {"occurred": 10, "announced": 10, "proposed": 4}


def priority(primary, modality, audience, total):
    """Review order only: specific channel, enacted modality, narrow audience."""
    kind = primary["kind"]
    if kind == "activity":
        base = (
            60 + 5 * primary["depth"] - (15 if primary["relation"] == "covers" else 0)
        )
    elif kind == "counterparty":
        share = min(primary["share"] / 0.5, 1)
        base = (
            30 + round(10 * share)
            if primary["affected_depth"] > 1
            else 40 + round(20 * share)
        )
    elif kind == "trade":
        base = 25
    else:
        base = 15
    place = primary.get("geography")
    if place == "unconfirmed":
        base -= 15
    elif place == "registration_region_match":
        base += 5
    rarity = round(20 * (1 - audience / total)) if total else 0
    return base + MODALITY.get(modality, 0) + rarity


def unconfirmed(channels):
    """What the found link still needs before it can be called applicable."""
    needs = []
    for channel in channels:
        needs.extend(channel.get("unconfirmed", []))
        if channel.get("geography") == "unconfirmed":
            needs.append("operating_region")
    return sorted(set(needs))


def used_channel(discovery, feature_refs, fact_refs):
    """The strongest found channel whose feature AND event fact the bridge cites.

    Citing the OKVED code next to a loan flag while quoting only the rate fact
    is a rate bridge, not an activity one: a channel counts only when the
    decision quotes one of the facts that opened it.
    """
    features, facts = set(feature_refs), set(fact_refs)
    for channel in discovery["channels"]:
        if features.intersection(channel["feature_refs"]) and facts.intersection(
            channel["event_fact_ids"]
        ):
            return channel
    return None


def channel_is_macro(discovery, channel):
    """Economy-wide channel, or a specific one that reaches most of the portfolio."""
    if channel["kind"] in MACRO:
        return True
    total = discovery["portfolio"]
    return bool(total) and discovery["audiences"]["specific"] / total >= BROAD_SHARE


def match_event(news_id, event, scope_record, profiles):
    """Match one event against the whole portfolio. Returns {company_id: match}.

    The audience of a match is counted among companies reached through the same
    kind of channel: specific (activity, counterparty, trade) or economy-wide.
    A rate decision reaching 90 borrowers must not make a niche activity match
    look broad, and a sector rule reaching most of the portfolio is broad even
    though each company matched by its own activity code.
    """
    scope = (scope_record or {}).get("scope")
    known_regions = {_stem(p["raw"].get("REGION", "")) for p in profiles.values()}
    found = {
        uid: chans
        for uid, profile in profiles.items()
        if (chans := channels_for(news_id, event, scope, profile, known_regions))
    }
    total = len(profiles)
    specific = sum(1 for chans in found.values() if chans[0]["kind"] in SPECIFIC)
    result = {}
    for uid, chans in found.items():
        primary = chans[0]
        is_specific = primary["kind"] in SPECIFIC
        audience = specific if is_specific else len(found)
        broad = total > 0 and audience / total >= BROAD_SHARE
        breadth = (scope or {}).get("breadth")
        result[uid] = {
            "version": VERSION,
            "event_id": event["event_id"],
            "event_fingerprint": fingerprint(event),
            "scope_status": (scope_record or {}).get("status", "missing"),
            "scope_fingerprint": fingerprint(scope) if scope else None,
            "breadth": (scope or {}).get("breadth"),
            "company_id": uid,
            "primary": primary["kind"],
            "channels": chans,
            # Predicted before Semantic: an economy-wide event stays macro for a
            # company that also has an economy-wide channel (a rate decision for
            # a borrower whose code was named too). A company reachable only
            # through its activity stays specific. The channel Semantic actually
            # uses decides after the decision.
            "macro": not is_specific
            or broad
            or (
                breadth == "economy_wide"
                and any(channel["kind"] in MACRO for channel in chans)
            ),
            "unconfirmed": unconfirmed(chans),
            "audience": audience,
            "audiences": {"specific": specific, "any": len(found)},
            "portfolio": total,
            "priority": priority(primary, event["assertion_status"], audience, total),
        }
    return result


def match_pair(news_id, event, scope_record, profile, profiles):
    """Match for one company with the audience measured on the portfolio."""
    pool = dict(profiles)
    pool[profile["company_id"]] = profile
    return match_event(news_id, event, scope_record, pool).get(profile["company_id"])
