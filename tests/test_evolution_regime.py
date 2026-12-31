"""市场状态（regime）分类测试。"""

from __future__ import annotations

import math
import unittest

from fund_portfolio.evolution.regime import classify_regime


class TestRegimeClassification(unittest.TestCase):
    def test_bull_lowvol(self) -> None:
        navs = [100.0 * (1.0008 ** i) for i in range(120)]
        result = classify_regime(navs)
        self.assertEqual(result["trend"], "up")
        self.assertEqual(result["label"], "bull_lowvol")
        self.assertLess(result["vol_percentile"], 0.65)

    def test_bear_highvol(self) -> None:
        navs = [100.0 + 0.15 * i for i in range(60)]
        value = navs[-1]
        for i in range(60):
            value *= 0.985 if i % 2 == 0 else 1.005
            navs.append(value)
        result = classify_regime(navs)
        self.assertEqual(result["trend"], "down")
        self.assertIn(result["label"], ("bear_highvol", "bear_lowvol"))
        self.assertEqual(result["label"], "bear_highvol")

    def test_sideways(self) -> None:
        navs = [100.0 + 0.5 * math.sin(2.0 * math.pi * i / 20.0) for i in range(120)]
        result = classify_regime(navs)
        self.assertEqual(result["trend"], "sideways")
        self.assertTrue(result["label"].startswith("sideways"))

    def test_at_least_three_labels_and_deterministic(self) -> None:
        datasets = [
            [100.0 * (1.0008 ** i) for i in range(120)],
            [100.0 + 0.1 * i for i in range(120)],
            [100.0 + 0.5 * math.sin(2.0 * math.pi * i / 20.0) for i in range(120)],
        ]
        # 加入一个高波动下跌序列
        crash = [100.0 + 0.2 * i for i in range(60)]
        value = crash[-1]
        for i in range(60):
            value *= 0.97 if i % 2 == 0 else 1.015
            crash.append(value)
        datasets.append(crash)
        labels = {str(classify_regime(series)["label"]) for series in datasets}
        self.assertGreaterEqual(len(labels), 3)
        first = classify_regime(datasets[0])
        second = classify_regime(datasets[0])
        self.assertEqual(first, second)

    def test_only_uses_history_up_to_index(self) -> None:
        navs = [100.0 + 0.5 * math.sin(i / 3.0) + 0.02 * i for i in range(100)]
        base = classify_regime(navs, index=60)
        prefix = classify_regime(navs[:61], index=60)
        self.assertEqual(base, prefix)
        mutated_future = list(navs)
        for index in range(61, len(mutated_future)):
            mutated_future[index] *= 10.0
        self.assertEqual(base, classify_regime(mutated_future, index=60))

    def test_short_history_is_safe(self) -> None:
        result = classify_regime([1.0])
        self.assertIn("label", result)
        result2 = classify_regime([1.0, 1.01])
        self.assertIn("label", result2)


if __name__ == "__main__":
    unittest.main()
