"""Small geometry helpers. Everything works in miles and WGS84 degrees."""

import re

import numpy as np

EARTH_RADIUS_MILES = 3958.7613

US_STATES = {
    "AL": "Alabama",
    "AK": "Alaska",
    "AZ": "Arizona",
    "AR": "Arkansas",
    "CA": "California",
    "CO": "Colorado",
    "CT": "Connecticut",
    "DE": "Delaware",
    "DC": "District of Columbia",
    "FL": "Florida",
    "GA": "Georgia",
    "HI": "Hawaii",
    "ID": "Idaho",
    "IL": "Illinois",
    "IN": "Indiana",
    "IA": "Iowa",
    "KS": "Kansas",
    "KY": "Kentucky",
    "LA": "Louisiana",
    "ME": "Maine",
    "MD": "Maryland",
    "MA": "Massachusetts",
    "MI": "Michigan",
    "MN": "Minnesota",
    "MS": "Mississippi",
    "MO": "Missouri",
    "MT": "Montana",
    "NE": "Nebraska",
    "NV": "Nevada",
    "NH": "New Hampshire",
    "NJ": "New Jersey",
    "NM": "New Mexico",
    "NY": "New York",
    "NC": "North Carolina",
    "ND": "North Dakota",
    "OH": "Ohio",
    "OK": "Oklahoma",
    "OR": "Oregon",
    "PA": "Pennsylvania",
    "RI": "Rhode Island",
    "SC": "South Carolina",
    "SD": "South Dakota",
    "TN": "Tennessee",
    "TX": "Texas",
    "UT": "Utah",
    "VT": "Vermont",
    "VA": "Virginia",
    "WA": "Washington",
    "WV": "West Virginia",
    "WI": "Wisconsin",
    "WY": "Wyoming",
}
STATE_BY_NAME = {name.lower(): abbr for abbr, name in US_STATES.items()}

# Rough bounding box of the 50 states (Alaska and Hawaii included).
USA_BBOX = {"min_lat": 18.0, "max_lat": 72.0, "min_lon": -180.0, "max_lon": -66.0}


def is_in_usa_bbox(lat: float, lon: float) -> bool:
    return (
        USA_BBOX["min_lat"] <= lat <= USA_BBOX["max_lat"]
        and USA_BBOX["min_lon"] <= lon <= USA_BBOX["max_lon"]
    )


def normalize_place_name(name: str) -> str:
    """Key used to match town names across sources: 'St. Louis' == 'Saint Louis' == 'stlouis'."""
    s = name.lower().strip()
    s = s.replace("saint ", "st ").replace("st. ", "st ").replace("ste. ", "ste ")
    s = s.replace("sainte ", "ste ").replace("fort ", "ft ").replace("mount ", "mt ")
    s = re.sub(r"[^a-z0-9]", "", s)
    return s


def haversine_miles(lat1, lon1, lat2, lon2):
    """Great-circle distance in miles. Works on scalars or numpy arrays."""
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = np.sin(dlat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(a))


def to_unit_vectors(lats, lons) -> np.ndarray:
    """Lat/lon to 3D points on the unit sphere, so a KD-tree can search by real distance."""
    lat = np.radians(np.asarray(lats, dtype=float))
    lon = np.radians(np.asarray(lons, dtype=float))
    return np.column_stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)))


def miles_to_chord(miles: float) -> float:
    """Surface distance in miles to straight-line distance between unit-sphere points."""
    return 2 * np.sin(miles / (2 * EARTH_RADIUS_MILES))


def chord_to_miles(chord):
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.clip(np.asarray(chord) / 2, 0, 1))


def cumulative_miles(coords: np.ndarray) -> np.ndarray:
    """Distance from the first point to every point of a [lon, lat] polyline."""
    if len(coords) < 2:
        return np.zeros(len(coords))
    seg = haversine_miles(coords[:-1, 1], coords[:-1, 0], coords[1:, 1], coords[1:, 0])
    return np.concatenate(([0.0], np.cumsum(seg)))


def resample_polyline(coords: np.ndarray, step_miles: float) -> tuple[np.ndarray, np.ndarray]:
    """Points every `step_miles` along a [lon, lat] polyline, with their mile marker.

    Linear interpolation in lon/lat is fine at this step size (about a mile).
    """
    cum = cumulative_miles(coords)
    total = cum[-1]
    marks = np.arange(0.0, total, step_miles)
    marks = np.append(marks, total)
    lons = np.interp(marks, cum, coords[:, 0])
    lats = np.interp(marks, cum, coords[:, 1])
    return np.column_stack((lons, lats)), marks


def simplify_for_display(coords: np.ndarray, min_step_miles: float = 0.5) -> list[list[float]]:
    """Drop vertices closer than `min_step_miles` to the last kept one (keeps map payload small)."""
    if len(coords) <= 2:
        return np.round(coords, 5).tolist()
    cum = cumulative_miles(coords)
    keep = [0]
    last = 0.0
    for i in range(1, len(coords) - 1):
        if cum[i] - last >= min_step_miles:
            keep.append(i)
            last = cum[i]
    keep.append(len(coords) - 1)
    return np.round(coords[keep], 5).tolist()
