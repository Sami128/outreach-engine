import unittest

from src.llm import Usage, estimate_cost
from src.llm.pricing import PRICES, price_for


class EstimateCostTests(unittest.TestCase):
    def test_sonnet_tokens_and_searches(self):
        usage = Usage(input_tokens=1_000_000, output_tokens=1_000_000, web_searches=1_000)
        # $2 input + $10 output + $10 for a thousand searches
        self.assertAlmostEqual(estimate_cost("claude-sonnet-5-5", usage), 22.0)

    def test_the_first_real_run(self):
        usage = Usage(input_tokens=206_104, output_tokens=8_541, web_searches=17)
        self.assertAlmostEqual(estimate_cost("claude-sonnet-5-5", usage), 0.667618)

    def test_cached_tokens_are_priced_at_their_own_rates(self):
        usage = Usage(
            input_tokens=10_000, cache_write_tokens=100_000, cache_read_tokens=500_000
        )
        # $0.02 fresh input + $0.25 written at 1.25x + $0.05 read at $0.10 per million
        self.assertAlmostEqual(estimate_cost("claude-sonnet-5-5", usage), 0.32)

    def test_a_cached_run_costs_less_than_the_same_tokens_uncached(self):
        uncached = Usage(input_tokens=650_000)
        cached = Usage(input_tokens=5_000, cache_write_tokens=95_000, cache_read_tokens=550_000)
        self.assertLess(
            estimate_cost("claude-sonnet-5-5", cached),
            estimate_cost("claude-sonnet-5-5", uncached) / 3,
        )

    def test_unknown_model_is_none(self):
        self.assertIsNone(estimate_cost("some-future-model", Usage(10, 10, 0)))

    def test_a_dated_model_id_uses_the_base_price(self):
        self.assertIs(price_for("claude-sonnet-5-5-20261001"), PRICES["claude-sonnet-5-5"])
        self.assertIsNone(price_for("claude-sonnet-5-50"))

    def test_usage_adds_up_including_cached_tokens(self):
        total = Usage(1, 2, 3, 4, 5) + Usage(10, 20, 30, 40, 50)
        self.assertEqual(total, Usage(11, 22, 33, 44, 55))
        self.assertEqual(total.cached_tokens, 99)


if __name__ == "__main__":
    unittest.main()
