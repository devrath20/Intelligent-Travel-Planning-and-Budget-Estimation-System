import unittest

from app.services import (
    _distance_meters,
    apply_additional_transport_discount,
    apply_final_budget_reduction,
    apply_final_trip_reduction,
    estimate_budget,
    estimate_transport,
    increase_transport_cost_for_budget,
)


class EstimateBudgetTests(unittest.TestCase):
    def test_final_budget_reduction_scales_every_category_and_transport(self):
        budget = {
            "categories": {"stay": 100, "food": 50, "intercity_travel": 200},
            "total": 350,
            "adjustments": {},
        }
        transport = {
            "total": 200,
            "per_traveler": 100,
            "estimate_discount_percent": 20,
            "note": "Estimated transport.",
        }

        adjusted = apply_final_budget_reduction(budget, transport, 2)

        self.assertEqual(
            adjusted["categories"],
            {"stay": 60, "food": 30, "intercity_travel": 120},
        )
        self.assertEqual(adjusted["total"], 210)
        self.assertEqual(adjusted["adjustments"]["final_budget_reduction_percent"], 40)
        self.assertEqual(transport["total"], adjusted["categories"]["intercity_travel"])
        self.assertEqual(transport["per_traveler"], 60)
        self.assertEqual(transport["estimate_discount_percent"], 52)
        self.assertEqual(transport["final_budget_reduction_percent"], 40)

    def test_destination_profiles_change_daily_costs(self):
        transport = {"total": 0}
        india = estimate_budget(4, 2, 1, transport, "India", "Manali, Himachal Pradesh, India")
        switzerland = estimate_budget(4, 2, 1, transport, "Switzerland", "Zurich, Switzerland")

        self.assertEqual(india["destination_cost_basis"], "Manali destination profile")
        self.assertEqual(switzerland["destination_cost_basis"], "Zurich destination profile")
        self.assertLess(india["total"], switzerland["total"])

    def test_accommodation_uses_nights_not_trip_days(self):
        budget = estimate_budget(4, 2, 1, {"total": 0}, "India")

        self.assertEqual(budget["accommodation_nights"], 3)
        self.assertEqual(budget["categories"]["stay"], 68.85)

    def test_same_day_trip_has_no_accommodation_charge(self):
        budget = estimate_budget(1, 2, 1, {"total": 0}, "India")

        self.assertEqual(budget["accommodation_nights"], 0)
        self.assertEqual(budget["categories"]["stay"], 0)

    def test_budget_tiers_scale_daily_costs_but_keep_route_cost(self):
        transport = apply_final_trip_reduction(
            {"total": 250, "per_traveler": 125, "note": "Estimate."}, 2
        )
        low = estimate_budget(4, 2, 1, transport, "France", "Paris", "low")
        medium = estimate_budget(4, 2, 1, transport, "France", "Paris", "medium")
        high = estimate_budget(4, 2, 1, transport, "France", "Paris", "high")

        self.assertLess(low["total"], medium["total"])
        self.assertLess(medium["total"], high["total"])
        self.assertEqual(low["categories"]["intercity_travel"], 200)
        self.assertEqual(medium["categories"]["intercity_travel"], 200)
        self.assertEqual(high["categories"]["intercity_travel"], 200)

    def test_one_day_route_estimate_is_one_way(self):
        origin = {"lat": 48.8566, "lon": 2.3522}
        destination = {"lat": 51.5072, "lon": -0.1276}

        one_way = estimate_transport(origin, destination, 1, "flight", 1, False)
        return_trip = estimate_transport(origin, destination, 1, "flight", 1, True)

        self.assertFalse(one_way["round_trip"])
        self.assertTrue(return_trip["round_trip"])
        self.assertAlmostEqual(return_trip["total"], one_way["total"] * 2, places=1)

    def test_distance_estimates_apply_mode_specific_reductions(self):
        origin = {"lat": 0, "lon": 0}
        destination = {"lat": 0, "lon": 1}
        direct_distance = _distance_meters(0, 0, 0, 1) / 1000
        route_distance = direct_distance * 1.3
        travelers = 2
        raw_estimates = {
            "road": 20 + route_distance * 0.13,
            "train": max(10, direct_distance * 1.25 * 0.055) * travelers,
            "flight": (45 + direct_distance * 0.075) * travelers,
        }
        reductions = {"road": 50, "train": 55, "flight": 40}

        for mode, reduction in reductions.items():
            with self.subTest(mode=mode):
                estimate = estimate_transport(
                    origin, destination, travelers, mode, 1.25, round_trip=False
                )
                expected_total = round(
                    raw_estimates[mode] * 1.25 * (1 - reduction / 100), 2
                )

                self.assertEqual(estimate["total"], expected_total)
                self.assertEqual(estimate["estimate_discount_percent"], reduction)
                self.assertIn(f"{reduction}% planning reduction", estimate["note"])

    def test_successive_ten_percent_reductions_apply_to_all_estimates(self):
        origin = {"lat": 0, "lon": 0}
        destination = {"lat": 0, "lon": 1}
        base_reductions = {"road": 50, "train": 55, "flight": 40}
        travelers = 2

        for mode, base_reduction in base_reductions.items():
            with self.subTest(mode=mode):
                estimate = estimate_transport(
                    origin, destination, travelers, mode, 1, False
                )
                previous_total = estimate["total"]
                adjusted = apply_additional_transport_discount(estimate, travelers)
                expected_total = round(round(previous_total * 0.9, 2) * 0.9, 2)
                effective_reduction = round(
                    100 - (100 - base_reduction) * 0.9**2, 2
                )

                self.assertEqual(adjusted["total"], expected_total)
                self.assertEqual(
                    adjusted["total_before_additional_discount"], previous_total
                )
                self.assertEqual(
                    adjusted["additional_transport_discount_percent"], 10
                )
                self.assertEqual(
                    adjusted["additional_transport_discount_steps"], 2
                )
                self.assertEqual(
                    adjusted["combined_additional_transport_discount_percent"], 19
                )
                self.assertEqual(
                    adjusted["estimate_discount_percent"], effective_reduction
                )

    def test_additional_discount_preserves_live_provider_quote(self):
        transport = {
            "total": 1000,
            "per_traveler": 500,
            "price_source": "amadeus",
            "note": "Live Amadeus fare.",
        }

        adjusted = apply_additional_transport_discount(transport, 2)
        adjusted = increase_transport_cost_for_budget(adjusted, 2)
        adjusted = apply_final_trip_reduction(adjusted, 2)

        self.assertEqual(adjusted["total"], 712.8)
        self.assertEqual(adjusted["per_traveler"], 356.4)
        self.assertEqual(adjusted["provider_total"], 1000)
        self.assertEqual(adjusted["provider_per_traveler"], 500)
        self.assertEqual(
            adjusted["combined_additional_transport_discount_percent"], 19
        )
        self.assertEqual(adjusted["trip_cost_reduction_percent"], 20)
        self.assertIn("provider quote is unchanged", adjusted["note"])

    def test_travel_cost_increases_by_ten_percent_after_discounts(self):
        transport = {
            "total": 90,
            "per_traveler": 45,
            "estimate_discount_percent": 55,
            "note": "Estimated transport.",
        }

        adjusted = increase_transport_cost_for_budget(transport, 2)

        self.assertEqual(adjusted["total"], 99)
        self.assertEqual(adjusted["per_traveler"], 49.5)
        self.assertEqual(adjusted["total_before_budget_increase"], 90)
        self.assertEqual(adjusted["travel_cost_increase_percent"], 10)
        self.assertEqual(adjusted["estimate_discount_percent"], 50.5)

    def test_budget_tiers_apply_additional_reductions_to_non_travel_costs(self):
        transport = apply_final_trip_reduction(
            {"total": 100, "per_traveler": 50, "note": "Estimate."}, 2
        )
        medium = estimate_budget(2, 2, 1, transport, "India", "Manali")
        high = estimate_budget(2, 2, 1, transport, "India", "Manali", "high")

        self.assertEqual(
            medium["categories"],
            {
                "stay": 22.95,
                "food": 23.5,
                "experiences": 30.6,
                "intercity_travel": 80,
            },
        )
        self.assertNotIn("getting_around", medium["categories"])
        self.assertEqual(
            high["categories"],
            {
                "stay": 34.02,
                "food": 34.83,
                "experiences": 45.36,
                "intercity_travel": 80,
            },
        )
        self.assertNotIn("getting_around", high["categories"])
        self.assertEqual(medium["total"], 157.05)
        self.assertEqual(high["total"], 194.21)
        self.assertEqual(
            medium["adjustments"],
            {
                "travel_cost_increase_percent": 10,
                "other_cost_reduction_percent": 25,
                "food_cost_reduction_percent": 36,
                "food_cost_reduction_step_percent": 20,
                "food_cost_reduction_steps": 2,
                "budget_tier_reduction_percent": 15,
                "trip_cost_reduction_percent": 20,
            },
        )
        self.assertEqual(
            high["adjustments"],
            {
                "travel_cost_increase_percent": 10,
                "other_cost_reduction_percent": 25,
                "food_cost_reduction_percent": 36,
                "food_cost_reduction_step_percent": 20,
                "food_cost_reduction_steps": 2,
                "budget_tier_reduction_percent": 30,
                "trip_cost_reduction_percent": 20,
            },
        )


if __name__ == "__main__":
    unittest.main()
