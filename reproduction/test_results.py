"""Regression tests for the paper's aggregation and confidence intervals."""

import unittest

import numpy as np

import reproduce as study


class Results(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = study.validate_inputs()
        cls.primary, cls.independent, cls.means = study.summarize(cls.runs)

    def test_paired_intervals(self):
        table = study.table7(self.independent)
        self.assertEqual(len(table), 16)
        endpoint = table.loc[(table.arm == "O1") & (table.reference == "O0")]
        np.testing.assert_allclose(
            endpoint.estimate, [11.15625, 1.923847695, -16.5125, 4.015625], atol=1e-7
        )
        self.assertEqual(table.family.value_counts().to_dict(), {1: 7, 6: 6, 3: 3})
        boot = study.endpoint_bootstrap(self.independent)
        np.testing.assert_allclose(boot.lower, [5.975, 1.263151, -22.85], atol=1e-6)

    def test_reweighted_intervals_and_curves(self):
        table, policies, costs, _ = study.table8(self.independent)
        np.testing.assert_allclose(policies.cost, 44.915625)
        np.testing.assert_allclose(policies.weight, [1, 0.903498190591, 0.831298557159], atol=1e-10)
        self.assertEqual(costs.equivalent.tolist(), [True, False])
        np.testing.assert_allclose(
            table.estimate,
            [5.832121, 0.761271, -5.912975, 14.161085, 1.793074, -11.533428],
            atol=1e-6,
        )
        np.testing.assert_allclose(
            table.lower,
            [-0.008391, 0.266059, -11.375918, -5.699591, 0.883306, -20.577252],
            atol=1e-6,
        )
        np.testing.assert_allclose(
            table.upper, [12.906587, 1.394449, -1.927793, 34.167870, 2.932730, -4.864026], atol=1e-6
        )
        curves = study.incidence_curves(self.runs.loc[self.runs.cohort.eq("independent")], policies)
        self.assertTrue(curves.diff().iloc[1:].ge(0).all().all())
        np.testing.assert_allclose(curves.iloc[-1], [11.875, 16.581725, 21.765746], atol=1e-6)

    def test_primary_comparison(self):
        table = study.table9(self.primary)
        self.assertEqual(table.shape, (7, 4))
        np.testing.assert_allclose(
            table.loc["ReCAP"], [-120.296875, 458.286458, 99.034527, 1.484375], atol=1e-6
        )

    def test_operational_checks(self):
        stats = study.auxiliary(self.runs, self.independent, self.means)
        self.assertEqual(stats["immediate_only_action_changes"], ["TEST141"])
        self.assertEqual(stats["work_failures_by_penalty"]["O0"]["ten"], 397)
        self.assertEqual(stats["work_failures_by_penalty"]["O1"]["ten"], 16)
        self.assertEqual(stats["longer_with_no_worse_availability_or_loss"], 44)
        self.assertEqual(stats["shorter_gap_pairs"], 190)
        self.assertEqual(stats["evidence_origin"], {"response": 992, "patrol": 55})
        self.assertEqual(stats["controlled_revisit"][8], {"sum": 31, "size": 32})
        self.assertEqual(stats["controlled_revisit"][6], {"sum": 0, "size": 32})
        self.assertEqual(stats["history_first_difference"]["restore_vs_analyse"], 144)
        for sample, count in [("primary", 76), ("independent", 140)]:
            record = stats["nondominance_and_reopening"][sample]
            self.assertEqual(record["reopening"]["on_time"], count)
            self.assertEqual(record["admission"], ["O1"])


if __name__ == "__main__":
    unittest.main()
