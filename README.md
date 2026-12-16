# TripWise — Intelligent Travel Planner

A destination-based travel planning demo. Enter your starting point and destination, dates, group size, currency, and transport mode to generate a route map, travel estimate, day-by-day itinerary, nearby places, and a weather outlook. The map shows an approximate direct connection between locations, not turn-by-turn directions.

## Stack

- **API:** Python 3.11+ and FastAPI
- **Frontend:** Responsive HTML, CSS, and vanilla JavaScript
- **Database:** SQLite (no separate database service required)
- **API documentation:** Swagger UI at `/docs`; ReDoc at `/redoc`
- **Deployment:** Docker / Docker Compose

## Run locally

From the project root, create a virtual environment and install the backend dependencies:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
uvicorn app.main:app --app-dir backend --reload
```

Open [http://localhost:8000](http://localhost:8000). The SQLite database is created automatically at `data/roamwise.db` in the project root when using the default local setup. Search for both your starting point and destination; choose a travel mode to include the journey cost in the total. Destination search works worldwide without an API key through Open-Meteo's geocoding service. To use Geoapify search, nearby attractions, or flight offers, copy `.env.example` to `.env`, add the corresponding keys, then restart the API. Create an Amadeus Self-Service app to get the client ID and secret; keep them in `.env`, never in frontend code. Test credentials return test-environment data; use approved production credentials and set `AMADEUS_ENVIRONMENT=production` for live fares.

## Run with Docker

```powershell
docker compose up --build
```

Open [http://localhost:8000](http://localhost:8000). Set `GEOAPIFY_API_KEY`, `OPENTRIPMAP_API_KEY`, `AMADEUS_API_KEY`, and `AMADEUS_API_SECRET` in your shell or a root `.env` file before starting Compose to enable those integrations. Set `AMADEUS_ENVIRONMENT=production` with production credentials for live fares; `test` is the default and may return sample prices. Trip data is persisted in the `roamwise-data` volume.

## Integrations

| Provider | Used for | Credentials |
| --- | --- | --- |
| [OpenStreetMap](https://www.openstreetmap.org/) | Map tiles for the trip overview and location markers | No key required |
| [Geoapify](https://www.geoapify.com/) | Destination geocoding and live location search | Optional API key; Open-Meteo provides worldwide city search without a key |
| [Open-Meteo](https://open-meteo.com/) | Daily forecast for the destination and dates | No key required |
| [Frankfurter](https://www.frankfurter.app/) | USD-based estimate conversion to the selected currency | No key required |
| [OpenTripMap](https://opentripmap.io/) | Nearby places and points of interest | API key required for real attraction results |
| [Wikipedia](https://www.mediawiki.org/wiki/API:Geosearch) | Nearby landmark names, summaries, distance, and source links when OpenTripMap is not configured | No key required |
| [Amadeus for Developers](https://developers.amadeus.com/) | Lowest available flight offer for the selected dates and route | Client ID and secret required; production credentials for live fares |

Destination search is not limited to a preset list: type a city, town, or region for both the origin and destination, then select matching results. The chosen coordinates are used for route estimates. Geoapify is used when configured; otherwise Open-Meteo provides global city search. Nearby places use OpenTripMap when configured, with Wikipedia geosearch as the no-key fallback; linked article summaries are displayed in both the discovery list and itinerary. Weather and exchange rates are fetched live. Provider failures are shown in the result and do not discard the rest of the plan; a missing exchange rate returns an API error rather than presenting a misleading converted total.

The daily budget uses a **destination-specific profile** in USD for supported countries, with higher-cost city overrides for places such as Paris, London, Tokyo, and New York. Choose Low (0.65×), Medium (1×, default), or High (1.8×) to scale accommodation, food, and experience estimates. Getting-around costs are excluded from the budget. Food receives two successive 20% reductions (36% combined). Current Medium non-travel costs receive an additional 15% reduction; current High non-travel costs receive an additional 30% reduction. These tier reductions are applied after the general 25% non-travel reduction and do not affect route transport. Accommodation is estimated per shared room for `trip days - 1` nights, and other daily costs per traveler. Destinations without a matching country profile use a clearly labeled general fallback. Hotel, meal, and activity amounts are estimates, not live prices.

When Amadeus credentials are configured, flight budgets use the cheapest returned offer for the selected dates, nearest airports, traveler count, and selected currency. The test environment may return sample data; only production credentials return live offers. If the provider is not configured, no offer is found, or a request fails, the app clearly marks the flight price as a distance estimate instead. Distance-based estimates apply a 50% reduction for road, 55% for train, and 40% for flight, followed by two successive 10% reductions (19% combined) for every displayed transport amount. The budget then increases transport by 10%, reduces accommodation, food, and experiences by 25%, applies two successive 20% reductions to food (36% combined), applies a 20% reduction across the trip total, and then applies a final additional 40% reduction to the complete budget. Getting-around costs are excluded. Live Amadeus quotes are preserved in the API response and are not changed at the provider; the displayed planning amount reflects the planning adjustments. Train and road budgets remain distance-based estimates, not live fares, routes, or availability quotes. The selected currency conversion is supplied by Frankfurter.

## API

- `GET /api/health` — application and optional-key status
- `GET /api/destinations/search?query=...` — search worldwide destinations
- `GET /api/trips` — most recently saved trip summaries
- `POST /api/trips/plan` — generate and save a trip plan

Example request:

```json
{
  "origin": "New Delhi, India",
  "destination": "Paris",
  "start_date": "2026-12-21",
  "end_date": "2026-12-24",
  "travelers": 2,
  "currency": "EUR",
  "transport_mode": "flight",
  "budget_tier": "medium"
}
```

Trip dates may span up to 15 days. Valid transport modes are `flight`, `train`, and `road`; valid budget tiers are `low`, `medium`, and `high` (default `medium`). The estimate is a planning guide (accommodation estimated per shared room); personal spending is not included. Live weather availability depends on Open-Meteo's forecast horizon.

## Project layout

```text
backend/app/       FastAPI routes, settings, SQLite persistence, provider integrations
frontend/          Responsive travel planner interface
Dockerfile         Single-container API + static frontend
docker-compose.yml Persistent local demo deployment
```
