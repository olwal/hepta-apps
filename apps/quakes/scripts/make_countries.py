"""Generate src/quakes/static/countries.json: place name -> ISO 3166-1 alpha-2 code.

USGS place strings end in a country, a US state, or a region ("…, Japan", "…, CA",
"Fiji region", "south of the Kermadec Islands"). The page shows the code next to each
spike. Run once when the table needs refreshing:

    uv run --no-project --with pycountry python scripts/make_countries.py
"""

import json
from pathlib import Path

import pycountry

names: dict[str, str] = {}
for c in pycountry.countries:
    for attr in ("name", "common_name", "official_name"):
        n = getattr(c, attr, None)
        if n:
            names[n.lower()] = c.alpha_2

states = [
    "alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware", "florida",
    "hawaii", "idaho", "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana", "maine", "maryland",
    "massachusetts", "michigan", "minnesota", "mississippi", "missouri", "montana", "nebraska", "nevada",
    "new hampshire", "new jersey", "new mexico", "new york", "north carolina", "north dakota", "ohio", "oklahoma",
    "oregon", "pennsylvania", "rhode island", "south carolina", "south dakota", "tennessee", "texas", "utah",
    "vermont", "virginia", "washington", "west virginia", "wisconsin", "wyoming",
]
for s in states:
    names[s] = "US"
names["georgia"] = "GE"  # the country; USGS writes US places as "..., GA"

ALIASES = {
    "russia": "RU", "iran": "IR", "syria": "SY", "turkey": "TR", "türkiye": "TR", "taiwan": "TW",
    "south korea": "KR", "north korea": "KP", "vietnam": "VN", "laos": "LA", "bolivia": "BO", "venezuela": "VE",
    "tanzania": "TZ", "moldova": "MD", "micronesia": "FM", "federated states of micronesia": "FM",
    "burma": "MM", "myanmar": "MM", "dr congo": "CD", "democratic republic of the congo": "CD", "congo": "CG",
    "republic of the congo": "CG", "ivory coast": "CI", "cape verde": "CV", "east timor": "TL", "timor leste": "TL",
    "brunei": "BN", "macedonia": "MK", "czech republic": "CZ", "the bahamas": "BS", "bahamas": "BS",
    "u.s. virgin islands": "VI", "us virgin islands": "VI", "british virgin islands": "VG",
    "northern mariana islands": "MP", "mariana islands": "MP", "guam": "GU", "american samoa": "AS",
    "puerto rico": "PR", "saint helena": "SH", "falkland islands": "FK", "svalbard": "SJ", "jan mayen": "SJ",
    "wallis and futuna": "WF", "new caledonia": "NC", "french polynesia": "PF", "vanuatu": "VU",
    "south georgia and the south sandwich islands": "GS", "south sandwich islands": "GS", "south georgia island": "GS",
    "kermadec islands": "NZ", "macquarie island": "AU", "prince edward islands": "ZA", "bouvet island": "BV",
    "balleny islands": "AQ", "antarctica": "AQ", "south shetland islands": "AQ", "azores": "PT", "azores islands": "PT",
    "madeira": "PT", "canary islands": "ES", "andaman islands": "IN", "nicobar islands": "IN",
    "kuril islands": "RU", "kuril'sk": "RU", "kamchatka": "RU", "aleutian islands": "US", "rat islands": "US",
    "andreanof islands": "US", "fox islands": "US", "izu islands": "JP", "bonin islands": "JP", "ryukyu islands": "JP",
    "volcano islands": "JP", "easter island": "CL", "galapagos islands": "EC", "galápagos islands": "EC",
    "solomon islands": "SB", "santa cruz islands": "SB", "loyalty islands": "NC", "banda sea": "ID",
    "molucca sea": "ID", "celebes sea": "ID", "philippine islands": "PH", "mindanao": "PH", "luzon": "PH",
    "sumatra": "ID", "java": "ID", "bali": "ID", "sulawesi": "ID", "halmahera": "ID", "papua": "ID", "west papua": "ID",
    "new britain": "PG", "new ireland": "PG", "bougainville": "PG", "admiralty islands": "PG",
    "tonga islands": "TO", "fiji islands": "FJ", "samoa islands": "WS", "vanuatu islands": "VU",
    "xizang": "CN", "tibet": "CN", "hokkaido": "JP", "honshu": "JP", "kyushu": "JP", "shikoku": "JP",
    "mexico": "MX", "baja california": "MX", "gulf of california": "MX", "north island": "NZ", "south island": "NZ",
    "iceland": "IS", "greenland": "GL", "jamaica": "JM", "cayman islands": "KY", "dominican republic": "DO",
    "antarctic peninsula": "AQ", "d'entrecasteaux islands": "PG", "revilla gigedo islands": "MX",
    "severnaya zemlya": "RU", "franz josef land": "RU", "novaya zemlya": "RU", "mauritius - reunion": "MU",
    "gulf of california": "MX", "gulf of alaska": "US", "sea of okhotsk": "RU", "sea of japan": "JP",
    "haiti": "HT", "kazakhstan": "KZ", "uzbekistan": "UZ", "kyrgyzstan": "KG", "tajikistan": "TJ",
}
names.update(ALIASES)

out = Path(__file__).resolve().parent.parent / "src" / "quakes" / "static" / "countries.json"
out.write_text(json.dumps(dict(sorted(names.items())), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print(f"{len(names)} names -> {out}")
