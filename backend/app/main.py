from datetime import date
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator

from app.config import get_settings
from app.database import initialize_database, recent_trips, save_trip
from app.services import (
    ProviderError,
    apply_additional_transport_discount,
    apply_final_budget_reduction,
    apply_final_trip_reduction,
    build_itinerary,
    estimate_budget,
    geocode_destination,
    get_attractions,
    get_exchange_rate,
    get_live_flight_offer,
    get_weather,
    estimate_transport,
    increase_transport_cost_for_budget,
    search_destinations,
)

app = FastAPI(
    title="TripWise Travel Planner API",
    description=(
        "Plan a trip with nearby places, weather, currency conversion, and distance-based "
        "round-trip estimates for flights, trains, or road travel."
    ),
    version="1.0.0",
)


class PlanRequest(BaseModel):
    origin: str = Field(min_length=2, max_length=120)
    destination: str = Field(min_length=2, max_length=120)
    start_date: date
    end_date: date
    transport_mode: Literal["flight", "train", "road"] = "flight"
    budget_tier: Literal["low", "medium", "high"] = "medium"
    travelers: int = Field(default=2, ge=1, le=12)
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    origin_latitude: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    origin_longitude: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    origin_country: str | None = None
    origin_region: str | None = None
    origin_timezone: str | None = None
    origin_source: Literal["geoapify", "open_meteo_geocoding"] | None = None
    latitude: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    country: str | None = None
    region: str | None = None
    timezone: str | None = None
    location_source: Literal["geoapify", "open_meteo_geocoding"] | None = None

    @model_validator(mode="after")
    def validate_dates(self):
        if self.end_date < self.start_date:
            raise ValueError("End date must be on or after the start date.")
        if (self.end_date - self.start_date).days > 14:
            raise ValueError("Trips can be up to 15 days in this demo.")
        if (self.origin_latitude is None) != (self.origin_longitude is None):
            raise ValueError("Origin latitude and longitude must be provided together.")
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Destination latitude and longitude must be provided together.")
        return self


@app.on_event("startup")
def startup() -> None:
    initialize_database()


@app.get("/api/health")
def health() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "ok",
        "geoapify": "configured" if settings.geoapify_api_key else "not_configured",
        "opentripmap": "configured" if settings.opentripmap_api_key else "not_configured",
        "amadeus": "configured"
        if settings.amadeus_api_key and settings.amadeus_api_secret
        else "not_configured",
    }


@app.get("/api/trips")
def list_trips() -> dict:
    return {"trips": recent_trips()}


@app.get("/api/destinations/search")
async def destinations_search(query: str = Query(min_length=2, max_length=120)) -> dict:
    async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=5.0)) as client:
        try:
            places, providers = await search_destinations(client, query.strip())
        except ProviderError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"results": places, "providers": providers}


async def resolve_location(
    client: httpx.AsyncClient,
    name: str,
    latitude: float | None,
    longitude: float | None,
    country: str | None,
    region: str | None,
    timezone: str | None,
    source: str | None,
) -> tuple[dict[str, Any], dict[str, dict[str, str]]]:
    if latitude is None or longitude is None:
        return await geocode_destination(client, name)
    location = {
        "name": name,
        "lat": latitude,
        "lon": longitude,
        "country": country,
        "admin1": region,
        "timezone": timezone,
    }
    provider = source or "location_selection"
    return location, {provider: {"status": "selected", "message": "Using the selected search result"}}


@app.post("/api/trips/plan")
async def plan_trip(request: PlanRequest) -> dict:
    days = (request.end_date - request.start_date).days + 1
    async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=5.0)) as client:
        try:
            origin, origin_providers = await resolve_location(
                client,
                request.origin,
                request.origin_latitude,
                request.origin_longitude,
                request.origin_country,
                request.origin_region,
                request.origin_timezone,
                request.origin_source,
            )
            destination, destination_providers = await resolve_location(
                client,
                request.destination,
                request.latitude,
                request.longitude,
                request.country,
                request.region,
                request.timezone,
                request.location_source,
            )
        except ProviderError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        providers = {**origin_providers, **destination_providers}
        try:
            attractions, attraction_providers = await get_attractions(
                client, destination["lat"], destination["lon"], destination["name"]
            )
            providers.update(attraction_providers)
        except ProviderError as exc:
            attractions = []
            providers["opentripmap"] = {"status": "unavailable", "message": str(exc)}
        try:
            weather, providers["open_meteo"] = await get_weather(
                client,
                destination["lat"],
                destination["lon"],
                request.start_date,
                request.end_date,
            )
        except ProviderError as exc:
            weather = []
            providers["open_meteo"] = {"status": "unavailable", "message": str(exc)}
        try:
            rate, providers["frankfurter"] = await get_exchange_rate(client, request.currency)
        except ProviderError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Could not convert the budget to {request.currency}: {exc}",
            ) from exc
        flight_offer = None
        if request.transport_mode == "flight":
            try:
                flight_offer, providers["amadeus"] = await get_live_flight_offer(
                    client,
                    origin,
                    destination,
                    request.start_date,
                    request.end_date,
                    request.travelers,
                    request.currency,
                )
            except ProviderError as exc:
                providers["amadeus"] = {
                    "status": "unavailable",
                    "message": f"Amadeus flight search failed ({exc}); using a distance estimate.",
                }

    if origin["lat"] == destination["lat"] and origin["lon"] == destination["lon"]:
        raise HTTPException(status_code=422, detail="Choose different starting and destination locations.")

    transport = estimate_transport(
        origin,
        destination,
        request.travelers,
        request.transport_mode,
        rate,
        request.end_date > request.start_date,
    )
    if flight_offer:
        transport.update(
            {
                "price_source": "amadeus",
                "total": flight_offer["total"],
                "per_traveler": flight_offer["per_traveler"],
                "provider_currency": flight_offer["provider_currency"],
                "origin_airport": flight_offer["origin_airport"],
                "destination_airport": flight_offer["destination_airport"],
                "round_trip": flight_offer["round_trip"],
                "estimate_discount_percent": None,
                "cost_basis": "Live Amadeus offer; distance-estimate reduction not applied.",
                "note": flight_offer["note"],
            }
        )
    else:
        transport["price_source"] = "distance_estimate"
    transport = apply_additional_transport_discount(transport, request.travelers)
    transport = increase_transport_cost_for_budget(transport, request.travelers)
    transport = apply_final_trip_reduction(transport, request.travelers)
    budget = estimate_budget(
        days,
        request.travelers,
        rate,
        transport,
        destination.get("country"),
        destination.get("name"),
        request.budget_tier,
    )
    budget = apply_final_budget_reduction(budget, transport, request.travelers)
    budget["currency"] = request.currency
    transport_budget_note = (
        f"Transport uses the cheapest Amadeus offer returned for the selected dates in the "
        f"{flight_offer['environment']} environment."
        if flight_offer
        else "Transport uses a distance-based one-way or return estimate, not a live fare quote."
    )
    tier_adjustment_note = (
        f"An additional {budget['adjustments']['budget_tier_reduction_percent']}% "
        f"reduction is applied for the {request.budget_tier} budget tier. "
        if budget["adjustments"]["budget_tier_reduction_percent"]
        else ""
    )
    plan = {
        "origin": origin["name"],
        "origin_coordinates": {"lat": origin["lat"], "lon": origin["lon"]},
        "destination": destination["name"],
        "transport": transport,
        "coordinates": {"lat": destination["lat"], "lon": destination["lon"]},
        "location_details": {
            "country": destination.get("country"),
            "region": destination.get("admin1"),
            "timezone": destination.get("timezone"),
        },
        "start_date": request.start_date.isoformat(),
        "end_date": request.end_date.isoformat(),
        "days": days,
        "travelers": request.travelers,
        "budget_tier": request.budget_tier,
        "currency": request.currency,
        "exchange_rate": round(rate, 4),
        "budget": budget,
        "weather": weather,
        "attractions": attractions,
        "itinerary": build_itinerary(attractions, request.start_date, days, destination["name"]),
        "providers": providers,
        "budget_note": (
            f"{request.budget_tier.title()} budget tier; daily costs use the "
            f"{budget['destination_cost_basis']}. "
            f"Accommodation assumes one shared room per two travelers for "
            f"{budget['accommodation_nights']} night(s). "
            f"Travel cost is increased by {budget['adjustments']['travel_cost_increase_percent']}%; "
            f"other costs are reduced by {budget['adjustments']['other_cost_reduction_percent']}%. "
            f"Food costs receive {budget['adjustments']['food_cost_reduction_steps']} successive "
            f"{budget['adjustments']['food_cost_reduction_step_percent']}% reductions "
            f"({budget['adjustments']['food_cost_reduction_percent']}% combined). "
            f"All trip costs are then reduced by {budget['adjustments']['trip_cost_reduction_percent']}%. "
            f"The resulting full budget is reduced by an additional "
            f"{budget['adjustments']['final_budget_reduction_percent']}%. "
            f"{tier_adjustment_note}{transport_budget_note}"
        ),
    }
    plan["id"] = save_trip(plan)
    return plan


frontend_dir = Path(__file__).resolve().parents[2] / "frontend"
if frontend_dir.exists():
    app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="frontend")
