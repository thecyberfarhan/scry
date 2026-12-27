"""Offline reverse geocoding: a latitude/longitude to a human place name.

Standard-library only and fully offline. It never calls out to a map or geocoding
service (that would leak the target's position to a third party); instead it finds
the nearest populated place in a bundled GeoNames extract and reports how far that
place is from the pin, so the operator always knows how approximate the answer is.

Place data: GeoNames (https://www.geonames.org/), licensed CC BY 4.0. See the
headers of data/cities15000.tsv and data/admin1.tsv.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

_DATA = Path(__file__).parent / "data"
_CITIES_FILE = _DATA / "cities15000.tsv"
_ADMIN_FILE = _DATA / "admin1.tsv"

# ISO 3166-1 alpha-2 -> country name. Unknown codes fall back to the raw code.
_COUNTRY = {
    "AD": "Andorra", "AE": "United Arab Emirates", "AF": "Afghanistan", "AG": "Antigua and Barbuda",
    "AI": "Anguilla", "AL": "Albania", "AM": "Armenia", "AO": "Angola", "AR": "Argentina",
    "AT": "Austria", "AU": "Australia", "AW": "Aruba", "AZ": "Azerbaijan", "BA": "Bosnia and Herzegovina",
    "BB": "Barbados", "BD": "Bangladesh", "BE": "Belgium", "BF": "Burkina Faso", "BG": "Bulgaria",
    "BH": "Bahrain", "BI": "Burundi", "BJ": "Benin", "BN": "Brunei", "BO": "Bolivia", "BR": "Brazil",
    "BS": "Bahamas", "BT": "Bhutan", "BW": "Botswana", "BY": "Belarus", "BZ": "Belize", "CA": "Canada",
    "CD": "DR Congo", "CF": "Central African Republic", "CG": "Congo", "CH": "Switzerland",
    "CI": "Cote d'Ivoire", "CL": "Chile", "CM": "Cameroon", "CN": "China", "CO": "Colombia",
    "CR": "Costa Rica", "CU": "Cuba", "CV": "Cape Verde", "CY": "Cyprus", "CZ": "Czechia",
    "DE": "Germany", "DJ": "Djibouti", "DK": "Denmark", "DM": "Dominica", "DO": "Dominican Republic",
    "DZ": "Algeria", "EC": "Ecuador", "EE": "Estonia", "EG": "Egypt", "ER": "Eritrea", "ES": "Spain",
    "ET": "Ethiopia", "FI": "Finland", "FJ": "Fiji", "FM": "Micronesia", "FO": "Faroe Islands",
    "FR": "France", "GA": "Gabon", "GB": "United Kingdom", "GD": "Grenada", "GE": "Georgia",
    "GF": "French Guiana", "GG": "Guernsey", "GH": "Ghana", "GI": "Gibraltar", "GL": "Greenland",
    "GM": "Gambia", "GN": "Guinea", "GP": "Guadeloupe", "GQ": "Equatorial Guinea", "GR": "Greece",
    "GT": "Guatemala", "GU": "Guam", "GW": "Guinea-Bissau", "GY": "Guyana", "HK": "Hong Kong",
    "HN": "Honduras", "HR": "Croatia", "HT": "Haiti", "HU": "Hungary", "ID": "Indonesia",
    "IE": "Ireland", "IL": "Israel", "IM": "Isle of Man", "IN": "India", "IQ": "Iraq", "IR": "Iran",
    "IS": "Iceland", "IT": "Italy", "JE": "Jersey", "JM": "Jamaica", "JO": "Jordan", "JP": "Japan",
    "KE": "Kenya", "KG": "Kyrgyzstan", "KH": "Cambodia", "KI": "Kiribati", "KM": "Comoros",
    "KN": "Saint Kitts and Nevis", "KP": "North Korea", "KR": "South Korea", "KW": "Kuwait",
    "KY": "Cayman Islands", "KZ": "Kazakhstan", "LA": "Laos", "LB": "Lebanon", "LC": "Saint Lucia",
    "LI": "Liechtenstein", "LK": "Sri Lanka", "LR": "Liberia", "LS": "Lesotho", "LT": "Lithuania",
    "LU": "Luxembourg", "LV": "Latvia", "LY": "Libya", "MA": "Morocco", "MC": "Monaco", "MD": "Moldova",
    "ME": "Montenegro", "MG": "Madagascar", "MH": "Marshall Islands", "MK": "North Macedonia",
    "ML": "Mali", "MM": "Myanmar", "MN": "Mongolia", "MO": "Macao", "MQ": "Martinique", "MR": "Mauritania",
    "MT": "Malta", "MU": "Mauritius", "MV": "Maldives", "MW": "Malawi", "MX": "Mexico", "MY": "Malaysia",
    "MZ": "Mozambique", "NA": "Namibia", "NC": "New Caledonia", "NE": "Niger", "NG": "Nigeria",
    "NI": "Nicaragua", "NL": "Netherlands", "NO": "Norway", "NP": "Nepal", "NZ": "New Zealand",
    "OM": "Oman", "PA": "Panama", "PE": "Peru", "PF": "French Polynesia", "PG": "Papua New Guinea",
    "PH": "Philippines", "PK": "Pakistan", "PL": "Poland", "PR": "Puerto Rico", "PS": "Palestine",
    "PT": "Portugal", "PW": "Palau", "PY": "Paraguay", "QA": "Qatar", "RE": "Reunion", "RO": "Romania",
    "RS": "Serbia", "RU": "Russia", "RW": "Rwanda", "SA": "Saudi Arabia", "SB": "Solomon Islands",
    "SC": "Seychelles", "SD": "Sudan", "SE": "Sweden", "SG": "Singapore", "SI": "Slovenia",
    "SK": "Slovakia", "SL": "Sierra Leone", "SM": "San Marino", "SN": "Senegal", "SO": "Somalia",
    "SR": "Suriname", "SS": "South Sudan", "ST": "Sao Tome and Principe", "SV": "El Salvador",
    "SY": "Syria", "SZ": "Eswatini", "TC": "Turks and Caicos", "TD": "Chad", "TG": "Togo",
    "TH": "Thailand", "TJ": "Tajikistan", "TL": "Timor-Leste", "TM": "Turkmenistan", "TN": "Tunisia",
    "TO": "Tonga", "TR": "Turkey", "TT": "Trinidad and Tobago", "TW": "Taiwan", "TZ": "Tanzania",
    "UA": "Ukraine", "UG": "Uganda", "US": "United States", "UY": "Uruguay", "UZ": "Uzbekistan",
    "VA": "Vatican City", "VC": "Saint Vincent and the Grenadines", "VE": "Venezuela",
    "VG": "British Virgin Islands", "VI": "U.S. Virgin Islands", "VN": "Vietnam", "VU": "Vanuatu",
    "WS": "Samoa", "XK": "Kosovo", "YE": "Yemen", "YT": "Mayotte", "ZA": "South Africa",
    "ZM": "Zambia", "ZW": "Zimbabwe",
}

# Lazy caches, built once on first lookup.
_grid: dict[tuple[int, int], list[tuple[float, float, str, str, str]]] | None = None
_admin: dict[str, str] | None = None


def country_name(code: str | None) -> str | None:
    if not code:
        return None
    return _COUNTRY.get(code.upper(), code.upper())


def _load_admin() -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        with _ADMIN_FILE.open(encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("#"):
                    continue
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= 2:
                    out[parts[0]] = parts[1]
    except OSError:
        pass
    return out


def _load_grid() -> dict[tuple[int, int], list[tuple[float, float, str, str, str]]]:
    grid: dict[tuple[int, int], list[tuple[float, float, str, str, str]]] = {}
    try:
        with _CITIES_FILE.open(encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("#"):
                    continue
                parts = line.rstrip("\n").split("\t")
                if len(parts) < 4:
                    continue
                try:
                    lat = float(parts[0])
                    lon = float(parts[1])
                except ValueError:
                    continue
                name, cc = parts[2], parts[3]
                akey = parts[4] if len(parts) > 4 else ""
                grid.setdefault((int(math.floor(lat)), int(math.floor(lon))), []).append(
                    (lat, lon, name, cc, akey)
                )
    except OSError:
        pass
    return grid


def _ensure_loaded() -> None:
    global _grid, _admin
    if _grid is None:
        _grid = _load_grid()
    if _admin is None:
        _admin = _load_admin()


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def nearest_place(lat: float | None, lon: float | None) -> dict[str, Any] | None:
    """Nearest populated place to a point, offline. None if out of range or no data.

    Returns name, admin1 (region), country, country_code and the straight-line
    distance in km from the pin so the caller can show how approximate it is.
    """
    if lat is None or lon is None:
        return None
    try:
        lat = float(lat)
        lon = float(lon)
    except (TypeError, ValueError):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    _ensure_loaded()
    assert _grid is not None and _admin is not None
    if not _grid:
        return None

    clat, clon = int(math.floor(lat)), int(math.floor(lon))
    best: tuple[float, tuple[float, float, str, str, str]] | None = None
    # Expand square rings outward; once something is found, check one more ring
    # so a nearer place in an adjacent cell is not missed, then stop.
    found_radius: int | None = None
    for radius in range(0, 25):
        for dlat in range(-radius, radius + 1):
            for dlon in range(-radius, radius + 1):
                # Only the outer ring at this radius (inner ones already scanned).
                if radius and max(abs(dlat), abs(dlon)) != radius:
                    continue
                cell = _grid.get((clat + dlat, clon + dlon))
                if not cell:
                    continue
                for lt, ln, name, cc, akey in cell:
                    dist = _haversine_km(lat, lon, lt, ln)
                    if best is None or dist < best[0]:
                        best = (dist, (lt, ln, name, cc, akey))
        if best is not None:
            if found_radius is None:
                found_radius = radius
            elif radius > found_radius:
                break
    if best is None:
        return None

    dist, (_, _, name, cc, akey) = best
    return {
        "name": name,
        "admin1": _admin.get(akey) or None,
        "country_code": cc or None,
        "country": country_name(cc),
        "distance_km": round(dist, 1),
    }


def describe_place(lat: float | None, lon: float | None) -> str | None:
    """One-line human place label, e.g. 'Lahore, Punjab, Pakistan (~3 km away)'."""
    p = nearest_place(lat, lon)
    if not p:
        return None
    bits = [p["name"]]
    if p.get("admin1") and p["admin1"] != p["name"]:
        bits.append(p["admin1"])
    if p.get("country"):
        bits.append(p["country"])
    label = ", ".join(bits)
    d = p.get("distance_km")
    if d is not None:
        if d < 2:
            label += " (at the pin)"
        else:
            label += f" (~{d:g} km away)"
    return label
