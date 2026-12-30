import unittest
from datetime import date, timedelta

from firefly.date_scope import parse_scope


class DateScopeEdgeTests(unittest.TestCase):
    today = date(2030, 12, 30)

    def test_relative_intervals_include_both_ends(self):
        for text, offsets in (
            ("今明两天先别催我。", (0, 1)),
            ("明后两天请别提醒我", (1, 2)),
            ("今天照常，从明天到后天都不用再催我！", (1, 2)),
            ("今天至后天不要打扰我，明天照旧", (0, 2)),
            ("今天到后天别催，除了今天", (1, 2)),
        ):
            with self.subTest(text=text):
                self.assertEqual(parse_scope(text, self.today),
                                 {(self.today + timedelta(days=d)).isoformat() for d in offsets})

    def test_dates_and_exclusions_cross_year(self):
        for text in (
            "2030年12月31号至2031年1月3号别催，2031年1月2号除外，那天照旧。",
            "12月31日到1月3日都不要提醒我，除了1月2日。",
            "2030-12-31 到 2031-01-03 不用催我，2031-01-02 照常提醒。",
        ):
            with self.subTest(text=text):
                self.assertEqual(parse_scope(text, self.today),
                                 {"2030-12-31", "2031-01-01", "2031-01-03"})

    def test_calendar_and_horizon(self):
        self.assertEqual(parse_scope("2月28日到3月1日勿扰", date(2032, 2, 28)),
                         {"2032-02-28", "2032-02-29", "2032-03-01"})
        self.assertIsNone(parse_scope("2月28日到2月29日勿扰", date(2031, 2, 28)))
        self.assertEqual(parse_scope("1月28号到1月29号别催", self.today),
                         {"2031-01-28", "2031-01-29"})

    def test_only_speaker_request_after_quotation_counts(self):
        for text in (
            "同事说：“后天别催我。”我本人今天别提醒我，明天照旧。",
            "姐姐说「明天别催」我这边只想今天别催我。",
            "朋友说：『今天照常』，但我自己是今天别打扰我。",
        ):
            with self.subTest(text=text):
                self.assertEqual(parse_scope(text, self.today), {"2030-12-30"})

    def test_incomplete_unsafe_and_ordinary_requests_fall_through(self):
        for text in (
            "今天别提醒我", "别催我", "今天和后天别催我", "明天照常",
            "明天到后天照常", "今天到后天别催同学", "今天到后天别催我的朋友",
            "朋友说从明天到后天别催我", "我没说今明两天别催我",
            "今天到后天别催我？", "如果今明两天别催我就好了",
            "同事说：“今明两天别催我。”", "同事说：“今天照常。”她明天别催我。",
            "假如同事说：“明天照常。”我自己是今天别催我。",
            "同事说：“明天照常。”我没说今天别催我。", "昨天到后天别催我",
            "明天到今天别催我", "今天到下周别催我", "明天到后天别催我，周六除外",
            "明天到后天别催我，今天除外", "12月31日到1月32日别催我",
            "2029年12月31日到2031年1月1日别催我", "12月31日到1月30日别催我",
            "今明两天先别催我，算了", "今明两天别催我，明后两天也别催我",
            "今明两天别提醒我，明年元旦除外", "明天照旧，今明两天别催我",
        ):
            with self.subTest(text=text):
                self.assertIsNone(parse_scope(text, self.today))
