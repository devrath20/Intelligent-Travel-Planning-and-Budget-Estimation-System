import unittest
from datetime import date
from unittest.mock import AsyncMock, patch

from app.main import PlanRequest, plan_trip


class PlanCoordinateTests(unittest.IsolatedAsyncioTestCase):
    async def test_plan_response_includes_origin_coordinates_for_route_map(self):
        origin = {
            "name": "Bhopal",
            "lat": 23.2599,
            "lon": 77.4126,
            "country": "India",
            "admin1": "Madhya Pradesh",
            "timezone": "Asia/Kolkata",
        }
        destination = {
            "name": "Manali",
            "lat": 32.2396,
            "lon": 77.1887,
            "country": "India",
            "admin1": "Himachal Pradesh",
            "timezone": "Asia/Kolkata",
        }
        request = PlanRequest(
            origin="Bhopal",
            destination="Manali",
            start_date=date(2026, 12, 20),
            end_date=date(2026, 12, 22),
            transport_mode="road",
            currency="INR",
        )

        with (
            patch(
                "app.main.resolve_location",
                new=AsyncMock(side_effect=[(origin, {}), (destination, {})]),
            ),
            patch("app.main.get_attractions", new=AsyncMock(return_value=([], {}))),
            patch("app.main.get_weather", new=AsyncMock(return_value=([], {}))),
            patch("app.main.get_exchange_rate", new=AsyncMock(return_value=(1.0, {}))),
            patch("app.main.save_trip", return_value=1),
        ):
            plan = await plan_trip(request)

        self.assertEqual(
            plan["origin_coordinates"],
            {"lat": origin["lat"], "lon": origin["lon"]},
        )
        self.assertEqual(
            plan["coordinates"],
            {"lat": destination["lat"], "lon": destination["lon"]},
        )
        self.assertEqual(
            plan["transport"]["additional_transport_discount_steps"], 2
        )
        self.assertEqual(
            plan["transport"]["combined_additional_transport_discount_percent"], 19
        )
        self.assertEqual(
            plan["budget"]["categories"]["intercity_travel"],
            plan["transport"]["total"],
        )
        self.assertEqual(
            plan["budget"]["total"],
            round(sum(plan["budget"]["categories"].values()), 2),
        )
        self.assertEqual(
            plan["budget"]["adjustments"]["final_budget_reduction_percent"], 40
        )
        self.assertEqual(
            plan["transport"]["travel_cost_increase_percent"], 10
        )
        self.assertEqual(
            plan["budget"]["adjustments"]["other_cost_reduction_percent"], 25
        )
        self.assertEqual(
            plan["budget"]["adjustments"]["food_cost_reduction_percent"], 36
        )
        self.assertEqual(plan["budget"]["adjustments"]["food_cost_reduction_steps"], 2)
        self.assertNotIn("getting_around", plan["budget"]["categories"])
        self.assertEqual(
            plan["budget"]["adjustments"]["budget_tier_reduction_percent"], 15
        )
        self.assertEqual(
            plan["budget"]["adjustments"]["trip_cost_reduction_percent"], 20
        )


if __name__ == "__main__":
    unittest.main()
