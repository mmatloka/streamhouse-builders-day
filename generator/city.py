"""Warsaw: real hospitals (names and locations from OpenStreetMap), ambulance bases and incident scenes.

Hospital capabilities, bed counts and occupancy are SIMULATED for the demo. They are plausible, not
real, and the app says so on every page. Bases are synthetic district points, not real EMS stations.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Hospital:
    hospital_id: str
    name: str
    lat: float
    lon: float
    er_beds: int  # simulated ER treatment spaces
    occupied: int  # simulated occupancy when the run starts
    trauma_center: bool
    stroke_unit: bool
    cath_labs: int  # simulated cardiac catheterisation labs (STEMI)


HOSPITALS: tuple[Hospital, ...] = (
    Hospital("POL", "Szpital Południowy", 52.1463, 21.0351, 16, 11, True, True, 1),
    Hospital("MSW", "Państwowy Instytut Medyczny MSWiA", 52.1990, 20.9972, 26, 18, True, True, 2),
    Hospital("UCK", "Uniwersyteckie Centrum Kliniczne WUM", 52.2084, 20.9836, 30, 22, True, True, 2),
    Hospital("CZE", "Szpital Czerniakowski", 52.2053, 21.0371, 18, 12, False, False, 0),
    Hospital("WIM", "Centralny Szpital Kliniczny MON", 52.2522, 21.0894, 24, 17, True, True, 2),
    Hospital("GRO", "Szpital Grochowski", 52.2423, 21.0784, 16, 11, False, False, 1),
    Hospital("BRO", "Mazowiecki Szpital Bródnowski", 52.2909, 21.0443, 24, 17, False, True, 2),
    Hospital("BIE", "Szpital Bielański", 52.2866, 20.9503, 20, 14, False, True, 1),
    Hospital("WOL", "Szpital Wolski", 52.2260, 20.9717, 18, 12, False, True, 0),
)
HOSPITAL_BY_ID = {h.hospital_id: h for h in HOSPITALS}

# Synthetic ambulance bases, one per district.
BASES: dict[str, tuple[float, float]] = {
    "Ursynów": (52.1500, 21.0480),
    "Mokotów": (52.1930, 21.0280),
    "Wilanów": (52.1650, 21.0900),
    "Ochota": (52.2150, 20.9700),
    "Śródmieście": (52.2300, 21.0100),
    "Wola": (52.2350, 20.9600),
    "Bemowo": (52.2450, 20.9200),
    "Praga": (52.2500, 21.0600),
    "Żoliborz": (52.2700, 20.9850),
    "Bielany": (52.2900, 20.9500),
}

# Incident scenes: (label shown in the app, lat, lon)
SCENES: dict[str, tuple[str, float, float]] = {
    "ochota": ("Ochota, ul. Grójecka", 52.2160, 20.9780),
    "wola": ("Wola, ul. Górczewska", 52.2370, 20.9500),
    "kabaty": ("Ursynów, Kabaty", 52.1310, 21.0650),
    "praga": ("Praga-Północ, ul. Targowa", 52.2530, 21.0380),
    "zoliborz": ("Żoliborz, pl. Wilsona", 52.2690, 20.9840),
    "s2": ("S2 Południowa Obwodnica, węzeł Puławska", 52.1398, 21.0190),
    "natolin": ("Ursynów, Natolin", 52.1400, 21.0470),
    "bemowo": ("Bemowo, ul. Powstańców Śląskich", 52.2390, 20.9150),
    "sluzew": ("Mokotów, Służew", 52.1750, 21.0200),
}
