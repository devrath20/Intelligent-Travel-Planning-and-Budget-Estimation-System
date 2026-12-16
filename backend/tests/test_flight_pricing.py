import unittest
from datetime import date
from unittest.mock import patch

import httpx

from app.config import Settings
from app.services import get_live_flight_offer


class LiveFlightOfferTests(unittest.IsolatedAsyncioTestCase):
    async def test_returns_cheapest_offer_for_selected_route_and_dates(self):
        requests = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if request.url.path.endswith("/v1/security/oauth2/token"):
                return httpx.Response(200, json={"access_token": "test-token"})
            if request.url.path.endswith("/v1/reference-data/locations/airports"):
                iata_code = "AAA" if request.url.params["latitude"] == "48.85" else "BBB"
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "iataCode": iata_code,
                                "geoCode": {
                                    "latitude": float(request.url.params["latitude"]),
                                    "longitude": float(request.url.params["longitude"]),
                                },
                            }
                        ]
                    },
                )
            if request.url.path.endswith("/v2/shopping/flight-offers"):
                self.assertEqual(request.headers["authorization"], "Bearer test-token")
                self.assertEqual(request.url.params["originLocationCode"], "AAA")
                self.assertEqual(request.url.params["destinationLocationCode"], "BBB")
                self.assertEqual(request.url.params["departureDate"], "2026-12-20")
                self.assertEqual(request.url.params["returnDate"], "2026-12-24")
                self.assertEqual(request.url.params["adults"], "2")
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {"price": {"total": "410.50", "currency": "GBP"}},
                            {"price": {"total": "295.00", "currency": "GBP"}},
                        ]
                    },
                )
            if request.url.host == "api.frankfurter.dev":
                self.assertEqual(request.url.params["base"], "GBP")
                self.assertEqual(request.url.params["symbols"], "USD")
                return httpx.Response(200, json={"rates": {"USD": 1.25}})
            raise AssertionError(f"Unexpected request: {request.url}")

        settings = Settings(
            amadeus_api_key="test-client",
            amadeus_api_secret="test-secret",
            amadeus_environment="test",
        )
        with patch("app.services.get_settings", return_value=settings):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                offer, provider = await get_live_flight_offer(
                    client,
                    {"name": "Paris", "lat": 48.85, "lon": 2.35},
                    {"name": "London", "lat": 51.5, "lon": -0.12},
                    date(2026, 12, 20),
                    date(2026, 12, 24),
                    2,
                    "USD",
                )

        self.assertIsNotNone(offer)
        assert offer is not None
        self.assertEqual(offer["total"], 368.75)
        self.assertEqual(offer["per_traveler"], 184.38)
        self.assertEqual(offer["provider_currency"], "GBP")
        self.assertEqual(offer["origin_airport"], "AAA")
        self.assertEqual(offer["destination_airport"], "BBB")
        self.assertEqual(provider["status"], "demo")
        self.assertIn("test-environment", offer["note"])
        self.assertEqual(len(requests), 5)

    async def test_missing_credentials_reports_estimate_fallback(self):
        settings = Settings(amadeus_api_key="", amadeus_api_secret="")
        with patch("app.services.get_settings", return_value=settings):
            async with httpx.AsyncClient() as client:
                offer, provider = await get_live_flight_offer(
                    client,
                    {"name": "Paris", "lat": 48.85, "lon": 2.35},
                    {"name": "London", "lat": 51.5, "lon": -0.12},
                    date(2026, 12, 20),
                    date(2026, 12, 24),
                    2,
                    "EUR",
                )

        self.assertIsNone(offer)
        self.assertEqual(provider["status"], "not_configured")
        self.assertIn("distance estimate", provider["message"])


if __name__ == "__main__":
    unittest.main()
