from datetime import date
from math import asin, ceil, cos, radians, sin, sqrt
from typing import Any, Literal
from urllib.parse import quote

import httpx

from app.config import get_settings


class ProviderError(Exception):
    pass


async def _get_json(client: httpx.AsyncClient, url: str, **kwargs: Any) -> Any:
    try:
        response = await client.get(url, **kwargs)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ProviderError(str(exc)) from exc


async def _post_json(client: httpx.AsyncClient, url: str, **kwargs: Any) -> Any:
    try:
        response = await client.post(url, **kwargs)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ProviderError(str(exc)) from exc


async def get_live_flight_offer(
    client: httpx.AsyncClient,
    origin: dict[str, Any],
    destination: dict[str, Any],
    start_date: date,
    end_date: date,
    travelers: int,
    currency: str,
) -> tuple[dict[str, Any] | None, dict[str, str]]:
    settings = get_settings()
    if not settings.amadeus_api_key or not settings.amadeus_api_secret:
        return None, {
            "status": "not_configured",
            "message": "Set AMADEUS_API_KEY and AMADEUS_API_SECRET to search flight prices; using a distance estimate.",
        }
    if settings.amadeus_environment not in {"test", "production"}:
        raise ProviderError("AMADEUS_ENVIRONMENT must be either 'test' or 'production'.")
    if travelers > 9:
        return None, {
            "status": "unavailable",
            "message": "Amadeus flight search supports up to 9 adult travelers per request; using a distance estimate.",
        }

    api_host = (
        "https://api.amadeus.com"
        if settings.amadeus_environment == "production"
        else "https://test.api.amadeus.com"
    )
    token_payload = await _post_json(
        client,
        f"{api_host}/v1/security/oauth2/token",
        data={
            "grant_type": "client_credentials",
            "client_id": settings.amadeus_api_key,
            "client_secret": settings.amadeus_api_secret,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    access_token = token_payload.get("access_token")
    if not access_token:
        raise ProviderError("Amadeus did not return an access token.")
    headers = {"Authorization": f"Bearer {access_token}"}

    origin_airport = await _find_nearest_airport(client, api_host, headers, origin)
    destination_airport = await _find_nearest_airport(client, api_host, headers, destination)
    params: dict[str, Any] = {
        "originLocationCode": origin_airport["iataCode"],
        "destinationLocationCode": destination_airport["iataCode"],
        "departureDate": start_date.isoformat(),
        "adults": travelers,
        "currencyCode": currency,
        "max": 10,
    }
    if end_date > start_date:
        params["returnDate"] = end_date.isoformat()

    payload = await _get_json(
        client,
        f"{api_host}/v2/shopping/flight-offers",
        headers=headers,
        params=params,
    )
    offers = [
        offer
        for offer in payload.get("data", [])
        if offer.get("price", {}).get("total") is not None
    ]
    if not offers:
        return None, {
            "status": "unavailable",
            "message": f"Amadeus found no flight offers for {start_date.isoformat()} on this route; using a distance estimate.",
        }

    cheapest_offer = min(offers, key=lambda offer: float(offer["price"]["total"]))
    fare_currency = cheapest_offer["price"].get("currency", currency)
    total = float(cheapest_offer["price"]["total"])
    if fare_currency != currency:
        conversion_rate, _ = await get_exchange_rate(client, currency, fare_currency)
        total *= conversion_rate

    environment_note = (
        "Amadeus test-environment fare; it may be sample data."
        if settings.amadeus_environment == "test"
        else "Live Amadeus fare; price and availability can change."
    )
    return {
        "total": round(total, 2),
        "currency": currency,
        "provider_currency": fare_currency,
        "per_traveler": round(total / travelers, 2),
        "origin_airport": origin_airport["iataCode"],
        "destination_airport": destination_airport["iataCode"],
        "round_trip": end_date > start_date,
        "environment": settings.amadeus_environment,
        "note": environment_note,
    }, {
        "status": "live" if settings.amadeus_environment == "production" else "demo",
        "message": f"Cheapest of {len(offers)} Amadeus flight offers; {environment_note}",
    }


async def _find_nearest_airport(
    client: httpx.AsyncClient,
    api_host: str,
    headers: dict[str, str],
    location: dict[str, Any],
) -> dict[str, Any]:
    payload = await _get_json(
        client,
        f"{api_host}/v1/reference-data/locations/airports",
        headers=headers,
        params={
            "latitude": location["lat"],
            "longitude": location["lon"],
            "radius": 200,
            "page[limit]": 10,
            "sort": "distance",
        },
    )
    airports = [
        airport
        for airport in payload.get("data", [])
        if airport.get("iataCode")
        and airport.get("geoCode", {}).get("latitude") is not None
        and airport.get("geoCode", {}).get("longitude") is not None
    ]
    if not airports:
        raise ProviderError(f"Amadeus found no nearby airport for {location['name']}.")
    return min(
        airports,
        key=lambda airport: _distance_meters(
            location["lat"],
            location["lon"],
            airport["geoCode"]["latitude"],
            airport["geoCode"]["longitude"],
        ),
    )


async def search_destinations(
    client: httpx.AsyncClient, query: str
) -> tuple[list[dict[str, Any]], dict[str, dict[str, str]]]:
    settings = get_settings()
    geoapify_issue: str | None = None
    if settings.geoapify_api_key:
        try:
            payload = await _get_json(
                client,
                "https://api.geoapify.com/v1/geocode/search",
                params={
                    "text": query,
                    "limit": 6,
                    "format": "json",
                    "apiKey": settings.geoapify_api_key,
                },
            )
            results = [
                {
                    "name": result.get("formatted", query),
                    "lat": result["lat"],
                    "lon": result["lon"],
                    "country": result.get("country"),
                    "admin1": result.get("state"),
                    "timezone": result.get("timezone", {}).get("name"),
                    "source": "geoapify",
                }
                for result in payload.get("results", [])
                if "lat" in result and "lon" in result
            ]
            if results:
                return results, {
                    "geoapify": {"status": "live", "message": "Search results from Geoapify"}
                }
            geoapify_issue = "Geoapify returned no matching places"
        except ProviderError as exc:
            geoapify_issue = f"Geoapify search failed: {exc}"

    try:
        payload = await _get_json(
            client,
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": query, "count": 6, "language": "en", "format": "json"},
        )
    except ProviderError as exc:
        raise ProviderError(f"Location search is temporarily unavailable: {exc}") from exc

    results = [
        {
            "name": ", ".join(part for part in (result.get("name"), result.get("admin1"), result.get("country")) if part),
            "lat": result["latitude"],
            "lon": result["longitude"],
            "country": result.get("country"),
            "admin1": result.get("admin1"),
            "timezone": result.get("timezone"),
            "source": "open_meteo_geocoding",
        }
        for result in payload.get("results", [])
        if "latitude" in result and "longitude" in result
    ]
    query_terms = [term.strip(",").casefold() for term in query.split() if len(term.strip(",")) > 1]
    matches = [
        place
        for place in results
        if all(
            term in " ".join(
                str(place.get(field, "")) for field in ("name", "admin1", "country")
            ).casefold()
            for term in query_terms
        )
    ]
    if matches:
        results = matches[:6]
    located_results = [place for place in results if place.get("country")]
    if located_results:
        results = located_results
    if not results:
        raise ProviderError(f"No places found for “{query}”. Try a city, town, or region name.")

    providers = {
        "open_meteo_geocoding": {"status": "live", "message": "Worldwide location search from Open-Meteo"}
    }
    if settings.geoapify_api_key:
        providers["geoapify"] = {
            "status": "unavailable",
            "message": f"{geoapify_issue}; used Open-Meteo search instead",
        }
    else:
        providers["geoapify"] = {"status": "not_configured", "message": "Geoapify key not set"}
    return results, providers


async def geocode_destination(
    client: httpx.AsyncClient, query: str
) -> tuple[dict[str, Any], dict[str, dict[str, str]]]:
    results, providers = await search_destinations(client, query)
    return results[0], providers


async def get_attractions(
    client: httpx.AsyncClient, lat: float, lon: float, destination: str
) -> tuple[list[dict[str, Any]], dict[str, dict[str, str]]]:
    key = get_settings().opentripmap_api_key
    providers: dict[str, dict[str, str]] = {}
    if key:
        try:
            payload = await _get_json(
                client,
                "https://api.opentripmap.com/0.1/en/places/radius",
                params={
                    "radius": 12000,
                    "lon": lon,
                    "lat": lat,
                    "rate": 2,
                    "limit": 12,
                    "format": "json",
                    "apikey": key,
                },
            )
            places = []
            for place in payload:
                if not place.get("name"):
                    continue
                point = place.get("point", {})
                kinds = [part.replace("_", " ") for part in place.get("kinds", "").split(",")[:2]]
                places.append(
                    {
                        "name": place["name"],
                        "category": " · ".join(kinds) if kinds else "point of interest",
                        "distance": place.get("dist"),
                        "lat": point.get("lat"),
                        "lon": point.get("lon"),
                    }
                )
            if places:
                return places, {
                    "opentripmap": {"status": "live", "message": "Nearby places supplied by OpenTripMap"}
                }
            providers["opentripmap"] = {
                "status": "unavailable",
                "message": "OpenTripMap returned no nearby places; tried Wikipedia instead",
            }
        except ProviderError as exc:
            providers["opentripmap"] = {
                "status": "unavailable",
                "message": f"OpenTripMap request failed; tried Wikipedia instead: {exc}",
            }
    else:
        providers["opentripmap"] = {
            "status": "not_configured",
            "message": "No OpenTripMap key configured; using Wikipedia nearby landmarks",
        }

    try:
        places = await get_wikipedia_places(client, lat, lon, destination)
    except ProviderError as exc:
        providers["wikipedia"] = {"status": "unavailable", "message": str(exc)}
        return [], providers

    if places:
        providers["wikipedia"] = {
            "status": "live",
            "message": "Nearby landmark summaries sourced from Wikipedia articles",
        }
    else:
        providers["wikipedia"] = {
            "status": "unavailable",
            "message": "No geo-tagged Wikipedia landmarks found within 10 km",
        }
    return places, providers


async def get_wikipedia_places(
    client: httpx.AsyncClient, lat: float, lon: float, destination: str
) -> list[dict[str, Any]]:
    payload = await _get_json(
        client,
        "https://en.wikipedia.org/w/api.php",
        headers={
            "User-Agent": "TripWiseTravelPlanner/1.0 (https://www.mediawiki.org/wiki/API:Etiquette)"
        },
        params={
            "action": "query",
            "generator": "geosearch",
            "ggscoord": f"{lat}|{lon}",
            "ggsradius": 10000,
            "ggslimit": 10,
            "prop": "coordinates|extracts|description|info|pageimages",
            "exintro": 1,
            "explaintext": 1,
            "exsentences": 2,
            "inprop": "url",
            "piprop": "name|thumbnail",
            "pithumbsize": 640,
            "format": "json",
            "formatversion": 2,
        },
    )
    destination_name = destination.split(",", maxsplit=1)[0].strip().casefold()
    non_visitor_descriptions = (
        "constituency",
        "parliamentary",
        "lok sabha",
        "political party",
        "electoral district",
        "election",
        "government office",
        "institute",
        "school",
        "college",
        "suburb",
        "neighbourhood",
        "neighborhood",
        "residential",
        "railway station",
        "railway network",
        "place in",
        "council",
        "industry",
        "riot",
    )
    places = []
    for page in payload.get("query", {}).get("pages", []):
        title = page.get("title", "")
        if not title or title.casefold() == destination_name or title.casefold().startswith(f"{destination_name},"):
            continue
        category = page.get("description") or ""
        if not category or any(term in category.casefold() for term in non_visitor_descriptions):
            continue
        coordinates = page.get("coordinates", [])
        if not coordinates:
            continue
        point = coordinates[0]
        extract = page.get("extract") or category
        if not extract:
            continue
        thumbnail = page.get("thumbnail")
        image_title = page.get("pageimage")
        places.append(
            {
                "name": title,
                "category": category,
                "description": extract,
                "url": page.get("fullurl") or page.get("canonicalurl"),
                "image_url": (
                    thumbnail.get("source") if isinstance(thumbnail, dict) else None
                ),
                "image_page_url": (
                    "https://en.wikipedia.org/wiki/File:"
                    + quote(image_title.replace(" ", "_"), safe="")
                    if isinstance(image_title, str) and image_title
                    else None
                ),
                "distance": _distance_meters(lat, lon, point["lat"], point["lon"]),
                "lat": point["lat"],
                "lon": point["lon"],
            }
        )
    return places


def _distance_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    latitude_delta = radians(lat2 - lat1)
    longitude_delta = radians(lon2 - lon1)
    haversine = (
        sin(latitude_delta / 2) ** 2
        + cos(radians(lat1)) * cos(radians(lat2)) * sin(longitude_delta / 2) ** 2
    )
    return round(6_371_000 * 2 * asin(sqrt(haversine)))


async def get_weather(
    client: httpx.AsyncClient, lat: float, lon: float, start_date: date, end_date: date
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    payload = await _get_json(
        client,
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": lat,
            "longitude": lon,
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": "auto",
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
        },
    )
    daily = payload.get("daily", {})
    forecasts = []
    for index, forecast_date in enumerate(daily.get("time", [])):
        code = daily.get("weather_code", [])[index]
        forecasts.append(
            {
                "date": forecast_date,
                "condition": _weather_label(code),
                "high_c": daily.get("temperature_2m_max", [None])[index],
                "low_c": daily.get("temperature_2m_min", [None])[index],
                "rain_chance": daily.get("precipitation_probability_max", [None])[index],
            }
        )
    return forecasts, {"status": "live", "message": "Forecast from Open-Meteo"}


async def get_exchange_rate(
    client: httpx.AsyncClient, currency: str, base_currency: str = "USD"
) -> tuple[float, dict[str, str]]:
    if currency == base_currency:
        return 1.0, {
            "status": "not_needed",
            "message": f"{base_currency} is already the requested currency",
        }
    payload = await _get_json(
        client,
        "https://api.frankfurter.dev/v1/latest",
        params={"base": base_currency, "symbols": currency},
    )
    rate = payload.get("rates", {}).get(currency)
    if rate is None:
        raise ProviderError(f"Frankfurter did not return a {base_currency} → {currency} rate.")
    return float(rate), {
        "status": "live",
        "message": f"Live {base_currency} → {currency} exchange rate",
    }


def _weather_label(code: int) -> str:
    if code == 0:
        return "Clear skies"
    if code in (1, 2):
        return "Partly cloudy"
    if code == 3:
        return "Overcast"
    if code in (45, 48):
        return "Foggy"
    if code in (51, 53, 55, 56, 57):
        return "Drizzle"
    if code in (61, 63, 65, 66, 67, 80, 81, 82):
        return "Rain"
    if code in (71, 73, 75, 77, 85, 86):
        return "Snow"
    if code in (95, 96, 99):
        return "Thunderstorms"
    return "Variable"


def estimate_transport(
    origin: dict[str, Any],
    destination: dict[str, Any],
    travelers: int,
    mode: str,
    currency_rate: float,
    round_trip: bool = True,
) -> dict[str, Any]:
    discount_percent = {"road": 50, "train": 55, "flight": 40}[mode]
    direct_distance_km = _distance_meters(
        origin["lat"], origin["lon"], destination["lat"], destination["lon"]
    ) / 1000
    route_factor = {"flight": 1.0, "train": 1.25, "road": 1.3}[mode]
    route_distance_km = direct_distance_km * route_factor
    journey_multiplier = 2 if round_trip else 1
    vehicles = None

    if mode == "flight":
        one_way_per_traveler = 45 + direct_distance_km * 0.075
        total_usd = one_way_per_traveler * journey_multiplier * travelers
        cost_basis = f"Estimated {'return' if round_trip else 'one-way'} airfare per traveler from direct distance"
    elif mode == "train":
        one_way_per_traveler = max(10, route_distance_km * 0.055)
        total_usd = one_way_per_traveler * journey_multiplier * travelers
        cost_basis = f"Estimated {'return' if round_trip else 'one-way'} rail fare per traveler from approximate rail distance"
    else:
        vehicles = ceil(travelers / 4)
        one_way_per_vehicle = 20 + route_distance_km * 0.13
        total_usd = one_way_per_vehicle * journey_multiplier * vehicles
        cost_basis = f"Estimated {'return' if round_trip else 'one-way'} road cost for {vehicles} vehicle(s), shared by travelers"

    total = round(
        total_usd * currency_rate * (1 - discount_percent / 100), 2
    )
    return {
        "mode": mode,
        "round_trip": round_trip,
        "direct_distance_km": round(direct_distance_km, 1),
        "estimated_route_distance_km": round(route_distance_km, 1),
        "vehicles": vehicles,
        "total": total,
        "per_traveler": round(total / travelers, 2),
        "currency_rate_applied": currency_rate,
        "estimate_discount_percent": discount_percent,
        "cost_basis": cost_basis,
        "note": (
            f"Distance-based estimate after a {discount_percent}% planning reduction; "
            "not a live fare, route, or service-availability quote."
        ),
    }


ADDITIONAL_TRANSPORT_DISCOUNT_PERCENT = 10
ADDITIONAL_TRANSPORT_DISCOUNT_STEPS = 2
TRAVEL_COST_INCREASE_PERCENT = 10
OTHER_COST_REDUCTION_PERCENT = 25
FOOD_COST_REDUCTION_PERCENT = 20
FOOD_COST_REDUCTION_STEPS = 2
FINAL_TRIP_REDUCTION_PERCENT = 20
FINAL_BUDGET_REDUCTION_PERCENT = 40


def apply_additional_transport_discount(
    transport: dict[str, Any],
    travelers: int,
    discount_steps: int = ADDITIONAL_TRANSPORT_DISCOUNT_STEPS,
) -> dict[str, Any]:
    amount_before_discount = transport["total"]
    per_traveler_before_discount = transport["per_traveler"]
    reduction = ADDITIONAL_TRANSPORT_DISCOUNT_PERCENT / 100
    discounted_total = amount_before_discount
    for _ in range(discount_steps):
        discounted_total = round(discounted_total * (1 - reduction), 2)

    combined_reduction_percent = round(
        (1 - (1 - reduction) ** discount_steps) * 100, 2
    )
    transport["total_before_additional_discount"] = amount_before_discount
    transport["additional_transport_discount_percent"] = (
        ADDITIONAL_TRANSPORT_DISCOUNT_PERCENT
    )
    transport["additional_transport_discount_steps"] = discount_steps
    transport["combined_additional_transport_discount_percent"] = (
        combined_reduction_percent
    )
    transport["total"] = discounted_total
    transport["per_traveler"] = round(transport["total"] / travelers, 2)

    if transport.get("price_source") == "amadeus":
        transport["provider_total"] = amount_before_discount
        transport["provider_per_traveler"] = per_traveler_before_discount
        transport["note"] = (
            f"{transport['note']} The displayed amount includes {discount_steps} successive "
            f"{ADDITIONAL_TRANSPORT_DISCOUNT_PERCENT}% planning reductions "
            f"({combined_reduction_percent:g}% combined); the provider quote is unchanged."
        )
    else:
        estimate_discount = transport.get("estimate_discount_percent")
        if estimate_discount is not None:
            transport["estimate_discount_percent"] = round(
                100 - (100 - estimate_discount) * (1 - reduction) ** discount_steps,
                2,
            )
        transport["note"] = (
            f"{transport['note']} The displayed estimate includes {discount_steps} successive "
            f"{ADDITIONAL_TRANSPORT_DISCOUNT_PERCENT}% reductions "
            f"({combined_reduction_percent:g}% combined)."
        )
    return transport


def increase_transport_cost_for_budget(
    transport: dict[str, Any], travelers: int
) -> dict[str, Any]:
    previous_total = transport["total"]
    increase = TRAVEL_COST_INCREASE_PERCENT / 100
    transport["total_before_budget_increase"] = previous_total
    transport["travel_cost_increase_percent"] = TRAVEL_COST_INCREASE_PERCENT
    transport["total"] = round(previous_total * (1 + increase), 2)
    transport["per_traveler"] = round(transport["total"] / travelers, 2)

    estimate_discount = transport.get("estimate_discount_percent")
    if estimate_discount is not None:
        transport["estimate_discount_percent"] = round(
            100 - (100 - estimate_discount) * (1 + increase), 2
        )
    transport["note"] = (
        f"{transport['note']} Travel cost is increased by "
        f"{TRAVEL_COST_INCREASE_PERCENT}% for the budget."
    )
    return transport


def apply_final_trip_reduction(
    transport: dict[str, Any], travelers: int
) -> dict[str, Any]:
    previous_total = transport["total"]
    reduction = FINAL_TRIP_REDUCTION_PERCENT / 100
    transport["total_before_trip_reduction"] = previous_total
    transport["trip_cost_reduction_percent"] = FINAL_TRIP_REDUCTION_PERCENT
    transport["total"] = round(previous_total * (1 - reduction), 2)
    transport["per_traveler"] = round(transport["total"] / travelers, 2)

    estimate_discount = transport.get("estimate_discount_percent")
    if estimate_discount is not None:
        transport["estimate_discount_percent"] = round(
            100 - (100 - estimate_discount) * (1 - reduction), 2
        )
    transport["note"] = (
        f"{transport['note']} A further {FINAL_TRIP_REDUCTION_PERCENT}% planning "
        "reduction is applied across the trip estimate."
    )
    return transport


DAILY_COST_PROFILES_USD: dict[str, dict[str, float]] = {
    "india": {"stay": 45, "food": 18, "getting_around": 7, "experiences": 12},
    "indonesia": {"stay": 55, "food": 20, "getting_around": 10, "experiences": 16},
    "thailand": {"stay": 65, "food": 25, "getting_around": 12, "experiences": 20},
    "vietnam": {"stay": 45, "food": 18, "getting_around": 8, "experiences": 15},
    "nepal": {"stay": 40, "food": 18, "getting_around": 9, "experiences": 15},
    "sri lanka": {"stay": 50, "food": 20, "getting_around": 10, "experiences": 16},
    "malaysia": {"stay": 60, "food": 25, "getting_around": 12, "experiences": 20},
    "philippines": {"stay": 55, "food": 22, "getting_around": 12, "experiences": 18},
    "japan": {"stay": 100, "food": 45, "getting_around": 20, "experiences": 30},
    "south korea": {"stay": 90, "food": 40, "getting_around": 18, "experiences": 28},
    "china": {"stay": 80, "food": 35, "getting_around": 15, "experiences": 25},
    "singapore": {"stay": 140, "food": 50, "getting_around": 20, "experiences": 35},
    "united arab emirates": {"stay": 125, "food": 45, "getting_around": 20, "experiences": 30},
    "turkey": {"stay": 65, "food": 25, "getting_around": 12, "experiences": 20},
    "türkiye": {"stay": 65, "food": 25, "getting_around": 12, "experiences": 20},
    "france": {"stay": 125, "food": 50, "getting_around": 20, "experiences": 30},
    "italy": {"stay": 115, "food": 48, "getting_around": 18, "experiences": 28},
    "spain": {"stay": 100, "food": 40, "getting_around": 18, "experiences": 25},
    "portugal": {"stay": 90, "food": 38, "getting_around": 16, "experiences": 24},
    "united kingdom": {"stay": 130, "food": 55, "getting_around": 22, "experiences": 30},
    "ireland": {"stay": 135, "food": 55, "getting_around": 25, "experiences": 32},
    "germany": {"stay": 110, "food": 45, "getting_around": 20, "experiences": 28},
    "netherlands": {"stay": 125, "food": 50, "getting_around": 20, "experiences": 30},
    "switzerland": {"stay": 190, "food": 70, "getting_around": 30, "experiences": 45},
    "greece": {"stay": 100, "food": 40, "getting_around": 18, "experiences": 25},
    "united states": {"stay": 160, "food": 65, "getting_around": 30, "experiences": 40},
    "canada": {"stay": 135, "food": 55, "getting_around": 25, "experiences": 35},
    "mexico": {"stay": 75, "food": 30, "getting_around": 15, "experiences": 25},
    "australia": {"stay": 140, "food": 55, "getting_around": 25, "experiences": 35},
    "new zealand": {"stay": 125, "food": 50, "getting_around": 24, "experiences": 32},
    "brazil": {"stay": 70, "food": 28, "getting_around": 14, "experiences": 20},
    "south africa": {"stay": 70, "food": 28, "getting_around": 14, "experiences": 20},
    "morocco": {"stay": 55, "food": 22, "getting_around": 10, "experiences": 18},
    "egypt": {"stay": 45, "food": 20, "getting_around": 10, "experiences": 18},
    "iceland": {"stay": 190, "food": 70, "getting_around": 30, "experiences": 45},
    "austria": {"stay": 120, "food": 48, "getting_around": 20, "experiences": 28},
    "czechia": {"stay": 80, "food": 35, "getting_around": 14, "experiences": 22},
    "poland": {"stay": 75, "food": 32, "getting_around": 14, "experiences": 22},
    "croatia": {"stay": 95, "food": 38, "getting_around": 18, "experiences": 25},
}

CITY_DAILY_COST_PROFILES_USD: dict[str, dict[str, float]] = {
    "bali": {"stay": 75, "food": 28, "getting_around": 12, "experiences": 20},
    "delhi": {"stay": 75, "food": 28, "getting_around": 12, "experiences": 20},
    "dubai": {"stay": 145, "food": 55, "getting_around": 25, "experiences": 35},
    "london": {"stay": 160, "food": 60, "getting_around": 30, "experiences": 35},
    "manali": {"stay": 45, "food": 18, "getting_around": 8, "experiences": 15},
    "mumbai": {"stay": 95, "food": 35, "getting_around": 15, "experiences": 25},
    "new york": {"stay": 200, "food": 75, "getting_around": 35, "experiences": 45},
    "paris": {"stay": 155, "food": 60, "getting_around": 25, "experiences": 35},
    "reykjavik": {"stay": 220, "food": 75, "getting_around": 35, "experiences": 45},
    "tokyo": {"stay": 125, "food": 50, "getting_around": 25, "experiences": 35},
    "zurich": {"stay": 230, "food": 80, "getting_around": 35, "experiences": 50},
}

DEFAULT_DAILY_COST_PROFILE_USD = {
    "stay": 85,
    "food": 35,
    "getting_around": 15,
    "experiences": 22,
}


def estimate_budget(
    days: int,
    travelers: int,
    currency_rate: float,
    transport: dict[str, Any],
    destination_country: str | None = None,
    destination_name: str | None = None,
    budget_tier: Literal["low", "medium", "high"] = "medium",
) -> dict[str, Any]:
    country_key = (destination_country or "").casefold()
    city_key = (destination_name or "").split(",", maxsplit=1)[0].strip().casefold()
    if city_key in CITY_DAILY_COST_PROFILES_USD:
        per_person_daily = CITY_DAILY_COST_PROFILES_USD[city_key]
        cost_basis = f"{city_key.title()} destination profile"
    elif country_key in DAILY_COST_PROFILES_USD:
        per_person_daily = DAILY_COST_PROFILES_USD[country_key]
        cost_basis = f"{destination_country} destination profile"
    else:
        per_person_daily = DEFAULT_DAILY_COST_PROFILE_USD
        cost_basis = "general mid-range profile (country-specific costs unavailable)"

    tier_multipliers = {"low": 0.65, "medium": 1.0, "high": 1.8}
    tier_multiplier = tier_multipliers[budget_tier]
    tier_reductions = {"low": 0, "medium": 15, "high": 30}
    tier_reduction_percent = tier_reductions[budget_tier]
    accommodation_nights = max(0, days - 1)

    def adjusted_other_cost(
        amount: float,
        additional_reduction_percent: float = 0,
        additional_reduction_steps: int = 1,
    ) -> float:
        before_reduction = round(amount, 2)
        after_general_reduction = round(
            before_reduction * (1 - OTHER_COST_REDUCTION_PERCENT / 100), 2
        )
        after_tier_reduction = round(
            after_general_reduction * (1 - tier_reduction_percent / 100), 2
        )
        after_trip_reduction = round(
            after_tier_reduction * (1 - FINAL_TRIP_REDUCTION_PERCENT / 100), 2
        )
        adjusted_amount = after_trip_reduction
        for _ in range(additional_reduction_steps):
            adjusted_amount = round(
                adjusted_amount * (1 - additional_reduction_percent / 100), 2
            )
        return adjusted_amount

    categories = {
        "stay": adjusted_other_cost(per_person_daily["stay"] * tier_multiplier * accommodation_nights * max(1, (travelers + 1) // 2) * currency_rate),
        "food": adjusted_other_cost(
            per_person_daily["food"] * tier_multiplier * days * travelers * currency_rate,
            FOOD_COST_REDUCTION_PERCENT,
            FOOD_COST_REDUCTION_STEPS,
        ),
        "experiences": adjusted_other_cost(per_person_daily["experiences"] * tier_multiplier * days * travelers * currency_rate),
        "intercity_travel": transport["total"],
    }
    return {
        "currency": "",
        "budget_tier": budget_tier,
        "budget_tier_multiplier": tier_multiplier,
        "destination_cost_basis": cost_basis,
        "accommodation_nights": accommodation_nights,
        "adjustments": {
            "travel_cost_increase_percent": TRAVEL_COST_INCREASE_PERCENT,
            "other_cost_reduction_percent": OTHER_COST_REDUCTION_PERCENT,
            "food_cost_reduction_percent": round(
                100
                * (1 - (1 - FOOD_COST_REDUCTION_PERCENT / 100) ** FOOD_COST_REDUCTION_STEPS),
                2,
            ),
            "food_cost_reduction_step_percent": FOOD_COST_REDUCTION_PERCENT,
            "food_cost_reduction_steps": FOOD_COST_REDUCTION_STEPS,
            "budget_tier_reduction_percent": tier_reduction_percent,
            "trip_cost_reduction_percent": FINAL_TRIP_REDUCTION_PERCENT,
        },
        "categories": categories,
        "total": round(sum(categories.values()), 2),
    }


def apply_final_budget_reduction(
    budget: dict[str, Any], transport: dict[str, Any], travelers: int
) -> dict[str, Any]:
    reduction = FINAL_BUDGET_REDUCTION_PERCENT / 100
    for category, amount in budget["categories"].items():
        budget["categories"][category] = round(amount * (1 - reduction), 2)

    budget["total"] = round(sum(budget["categories"].values()), 2)
    budget["adjustments"]["final_budget_reduction_percent"] = (
        FINAL_BUDGET_REDUCTION_PERCENT
    )

    previous_transport_total = transport["total"]
    transport["total_before_budget_reduction"] = previous_transport_total
    transport["total"] = budget["categories"]["intercity_travel"]
    transport["per_traveler"] = round(transport["total"] / travelers, 2)
    transport["final_budget_reduction_percent"] = FINAL_BUDGET_REDUCTION_PERCENT
    estimate_discount = transport.get("estimate_discount_percent")
    if estimate_discount is not None:
        transport["estimate_discount_percent"] = round(
            100 - (100 - estimate_discount) * (1 - reduction), 2
        )
    transport["note"] = (
        f"{transport['note']} An additional {FINAL_BUDGET_REDUCTION_PERCENT}% "
        "reduction is applied to the full budget estimate."
    )
    return budget


def build_itinerary(
    attractions: list[dict[str, Any]], start_date: date, days: int, destination: str
) -> list[dict[str, Any]]:
    flexible_ideas = [
        {
            "name": f"Explore {destination} at your own pace",
            "category": "flexible day idea",
            "distance": None,
            "lat": None,
            "lon": None,
        },
        {
            "name": "Check out a local market or food street",
            "category": "flexible day idea",
            "distance": None,
            "lat": None,
            "lon": None,
        },
        {
            "name": "Try a neighborhood cafe and a local specialty",
            "category": "flexible day idea",
            "distance": None,
            "lat": None,
            "lon": None,
        },
        {
            "name": "Take a scenic walk through the area",
            "category": "flexible day idea",
            "distance": None,
            "lat": None,
            "lon": None,
        },
        {
            "name": "Leave time for a museum or public garden",
            "category": "flexible day idea",
            "distance": None,
            "lat": None,
            "lon": None,
        },
    ]
    itinerary = []
    for day_index in range(days):
        first_index = day_index * 2
        first = (
            attractions[first_index]
            if first_index < len(attractions)
            else flexible_ideas[(first_index - len(attractions)) % len(flexible_ideas)]
        )
        second_index = first_index + 1
        second = (
            attractions[second_index]
            if second_index < len(attractions)
            else flexible_ideas[(second_index - len(attractions)) % len(flexible_ideas)]
        )
        itinerary.append(
            {
                "date": (start_date.fromordinal(start_date.toordinal() + day_index)).isoformat(),
                "day": day_index + 1,
                "morning": first,
                "afternoon": second,
                "note": (
                    "Check opening hours and travel time before you go."
                    if second_index < len(attractions)
                    else "Keep this part flexible or revisit a favorite nearby."
                ),
            }
        )
    return itinerary
