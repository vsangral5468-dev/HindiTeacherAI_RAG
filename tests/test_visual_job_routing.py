from __future__ import annotations

import unittest

from src.rag_v2.build_visual_jobs import route_region


class VisualJobRoutingTests(unittest.TestCase):
    def test_ocr_needed_eligible_region_is_queued_for_both_models(self) -> None:
        result = route_region("raster_visual_candidate", True)
        self.assertEqual(
            result,
            {"queue_for_visual": True, "queue_for_ocr": True},
        )

    def test_eligible_region_without_ocr_need_is_visual_only(self) -> None:
        result = route_region("chart_or_graph_candidate", False)
        self.assertEqual(
            result,
            {"queue_for_visual": True, "queue_for_ocr": False},
        )

    def test_ocr_needed_ineligible_region_remains_ocr_only(self) -> None:
        result = route_region("unclassified_visual_candidate", True)
        self.assertEqual(
            result,
            {"queue_for_visual": False, "queue_for_ocr": True},
        )

    def test_ineligible_region_without_ocr_need_is_not_queued(self) -> None:
        result = route_region("unclassified_visual_candidate", False)
        self.assertEqual(
            result,
            {"queue_for_visual": False, "queue_for_ocr": False},
        )


if __name__ == "__main__":
    unittest.main()
