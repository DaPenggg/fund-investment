"""策略基因变异、交叉、确定性与 meta_genome 测试。"""

from __future__ import annotations

import copy
import random
import unittest

from fund_portfolio.evolution.genes import (
    DEFAULT_META_GENOME,
    META_FIELDS,
    crossover_gene,
    default_gene,
    diff_gene,
    gene_fingerprint,
    genes_equal,
    mutate_gene,
    normalize_weights,
    validate_gene,
)


class TestGenes(unittest.TestCase):
    def setUp(self) -> None:
        self.gene = default_gene({"A": 0.4, "B": 0.35, "C": 0.25})
        # 给基线增加非零信号，便于测试变异
        self.gene["momentum_weight"] = 0.2
        self.gene["rsi_weight"] = -0.1

    def test_default_gene_valid_and_meta_keys(self) -> None:
        validate_gene(self.gene)
        self.assertEqual(self.gene["version"], "v0")
        self.assertEqual(set(self.gene["meta_genome"]), set(META_FIELDS))
        self.assertEqual(set(DEFAULT_META_GENOME), set(META_FIELDS))
        self.assertAlmostEqual(sum(self.gene["target_weights"].values()), 1.0)

    def test_mutation_deterministic_same_seed(self) -> None:
        rng_a = random.Random(1234)
        rng_b = random.Random(1234)
        child_a, lineage_a = mutate_gene(
            self.gene, rng_a, seed=1234, generation=1, parent_ids=["g_parent"]
        )
        child_b, lineage_b = mutate_gene(
            self.gene, rng_b, seed=1234, generation=1, parent_ids=["g_parent"]
        )
        self.assertEqual(child_a, child_b)
        self.assertEqual(lineage_a, lineage_b)
        self.assertEqual(lineage_a["seed"], 1234)
        self.assertEqual(lineage_a["parents"], ["g_parent"])
        self.assertTrue(lineage_a["operations"])
        self.assertNotEqual(gene_fingerprint(child_a), gene_fingerprint(self.gene))
        # 子代不修改父代
        self.assertEqual(self.gene["target_weights"], {"A": 0.4, "B": 0.35, "C": 0.25})
        validate_gene(child_a)

    def test_different_seeds_produce_different_children(self) -> None:
        children = set()
        for seed in range(6):
            child, _ = mutate_gene(
                self.gene, random.Random(seed), seed=seed, generation=1
            )
            children.add(gene_fingerprint(child))
        self.assertGreater(len(children), 1)

    def test_meta_genome_can_mutate_and_bounds(self) -> None:
        changed = False
        for seed in range(30):
            child, _ = mutate_gene(
                self.gene, random.Random(seed), seed=seed, generation=2
            )
            validate_gene(child)
            self.assertGreaterEqual(child["rebalance_threshold"], 0.01)
            self.assertLessEqual(child["rebalance_threshold"], 0.25)
            self.assertGreaterEqual(child["momentum_weight"], -0.8)
            self.assertLessEqual(child["momentum_weight"], 0.8)
            self.assertGreater(child["rsi_overbought"], child["rsi_oversold"])
            meta = child["meta_genome"]
            for key in META_FIELDS:
                self.assertIn(key, meta)
            self.assertGreaterEqual(meta["mutation_scale"], 0.02)
            self.assertLessEqual(meta["elitism"], 0.30)
            if any(meta[key] != self.gene["meta_genome"][key] for key in META_FIELDS):
                changed = True
        self.assertTrue(changed)

    def test_crossover_deterministic_and_valid(self) -> None:
        parent_a, _ = mutate_gene(self.gene, random.Random(1), seed=1, generation=1)
        parent_b, _ = mutate_gene(self.gene, random.Random(2), seed=2, generation=1)
        child_a, lineage_a = crossover_gene(
            parent_a,
            parent_b,
            random.Random(99),
            seed=99,
            generation=2,
            parent_ids=["g_a", "g_b"],
        )
        child_b, lineage_b = crossover_gene(
            parent_a,
            parent_b,
            random.Random(99),
            seed=99,
            generation=2,
            parent_ids=["g_a", "g_b"],
        )
        self.assertEqual(child_a, child_b)
        self.assertEqual(lineage_a, lineage_b)
        self.assertEqual(lineage_a["parents"], ["g_a", "g_b"])
        validate_gene(child_a)
        self.assertAlmostEqual(sum(child_a["target_weights"].values()), 1.0, places=6)

    def test_diff_and_equality_ignore_metadata_version(self) -> None:
        changed = copy.deepcopy(self.gene)
        changed["version"] = "v9"
        self.assertTrue(genes_equal(self.gene, changed))
        self.assertEqual(diff_gene(self.gene, changed), {})
        changed["rebalance_threshold"] = 0.08
        changed["target_weights"]["A"] = 0.45
        changed["target_weights"]["B"] = 0.30
        changed["meta_genome"]["mutation_scale"] = 0.2
        self.assertFalse(genes_equal(self.gene, changed))
        diff = diff_gene(self.gene, changed)
        self.assertIn("rebalance_threshold", diff)
        self.assertIn("target_weights", diff)
        self.assertIn("meta_genome", diff)

    def test_validate_gene_rejects_invalid(self) -> None:
        bad = copy.deepcopy(self.gene)
        bad["target_weights"] = {"A": 0.7, "B": 0.7}
        with self.assertRaises(ValueError):
            validate_gene(bad)
        bad2 = copy.deepcopy(self.gene)
        del bad2["rsi_window"]
        with self.assertRaises(ValueError):
            validate_gene(bad2)
        self.assertEqual(normalize_weights({"A": 0, "B": 0}), {"A": 0.5, "B": 0.5})


if __name__ == "__main__":
    unittest.main()
