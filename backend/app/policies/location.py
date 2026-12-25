"""Calculate approximate straight-line food-delivery travel time."""

import math


def haversine_distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return great-circle distance in kilometers for two validated coordinates."""
    earth_radius_km = 6371.0088
    lat1_r, lat2_r = math.radians(lat1), math.radians(lat2)
    delta_lat = math.radians(lat2 - lat1)
    delta_lon = math.radians(lon2 - lon1)
    value = math.sin(delta_lat / 2) ** 2 + math.cos(lat1_r) * math.cos(lat2_r) * math.sin(delta_lon / 2) ** 2
    return 2 * earth_radius_km * math.asin(math.sqrt(min(1.0, value)))


def travel_minutes(distance_km: float) -> int:
    """Convert distance to the blueprint's rounded-up 20 km/h travel estimate."""
    return math.ceil(distance_km / 20 * 60)
