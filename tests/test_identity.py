import json
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

from firefly import identity


class IdentityTests(unittest.TestCase):
    def test_display_names_and_aliases_resolve_without_changing_input(self):
        cases = {
            "流萤": ("ＦＩＲＥＦＬＹ", "AR-26710", "流螢"),
            "福尔摩斯": ("Sherlock  HOLMES", "夏洛克・福尔摩斯", "福爾摩斯"),
            "华生": ("Dr. Watson", "约翰·华生"),
            "伊丽莎白·班纳特": ("伊丽莎白", "Elizabeth Bennet", "Lizzy"),
            "爱丽丝": (" Alice ", "愛麗絲"),
            "诸葛亮": ("孔明", "诸葛孔明", "Zhuge Liang"),
            "孙悟空": ("齐天大圣", "悟空", "Sun Wukong"),
        }
        self.assertEqual(identity.list_presets(), list(cases))
        for canonical, aliases in cases.items():
            base = identity.lookup(canonical)
            self.assertEqual(base["canonical_name"], canonical)
            self.assertEqual(base["name"], canonical)
            for alias in aliases:
                with self.subTest(alias=alias):
                    self.assertEqual(identity.lookup(alias), dict(base, name=alias))

    def test_every_declared_alias_maps_back_to_its_own_record(self):
        # A later preset must never silently take over a previous one's alias.
        for canonical, record in identity._PRESETS.items():
            for name in (canonical, *record["aliases"]):
                with self.subTest(alias=name):
                    self.assertEqual(identity.lookup(name)["canonical_name"], canonical)

    def test_unknown_and_partial_names_stay_local_and_have_no_profile(self):
        with patch("socket.getaddrinfo") as resolve, patch("socket.socket") as connect:
            for name in ("林晓", "王小明", "Evan", "Alice Brown", "老福尔摩斯", "流萤同学",
                         "不是悟空", "Watso", "Dr. Watson / Alice", "爱\u200b丽丝", "", None, 1):
                with self.subTest(name=name):
                    self.assertIsNone(identity.lookup(name))
            self.assertEqual(identity.lookup("Alice")["canonical_name"], "爱丽丝")
            resolve.assert_not_called()
            connect.assert_not_called()

    def test_source_destinations_and_work_titles(self):
        paths = {
            "流萤": ("崩坏：星穹铁道", "github.com", ["/data/firefly_knowledge.json"]),
            "福尔摩斯": ("福尔摩斯探案集", "www.gutenberg.org", ["/1661-h.htm"]),
            "华生": ("福尔摩斯探案集", "www.gutenberg.org", ["/1661-h.htm"]),
            "伊丽莎白·班纳特": ("傲慢与偏见", "www.gutenberg.org", ["/1342-h.htm"]),
            "爱丽丝": ("爱丽丝漫游奇境", "www.gutenberg.org", ["/11-h.htm"]),
            "诸葛亮": ("三国演义", "zh.wikisource.org", ["/三國演義/第038回"]),
            "孙悟空": ("西游记", "zh.wikisource.org", ["/西遊記/第001回", "/西遊記/第014回"]),
        }
        for name, (work, host, endings) in paths.items():
            with self.subTest(name=name):
                card = identity.lookup(name)
                self.assertEqual(card["kind"], "firefly" if name == "流萤" else "literary")
                self.assertIn(f"《{work}》", card["background"])
                self.assertIn(f"《{work}》", card["tagline"])
                self.assertEqual(len(card["sources"]), len(endings))
                for source, ending in zip(card["sources"], endings):
                    self.assertTrue(source["title"])
                    url = urlsplit(source["url"])
                    self.assertEqual((url.scheme, url.netloc, url.query), ("https", host, ""))
                    self.assertTrue(unquote(url.path).endswith(ending))

    def test_firefly_summary_matches_checked_in_knowledge(self):
        path = Path(__file__).resolve().parents[1] / "data" / "firefly_knowledge.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        facts = dict(row["content"].split("：", 1)
                     for row in data["character_card"]["profile_基本信息"])
        card = identity.lookup(facts["外文名"])
        for field in ("名称", "全名/编号", "出身", "阵营/派系"):
            self.assertIn(facts[field], card["background"])
        self.assertIn(facts["全名/编号"], card["examples"][3]["assistant"])

    def test_cards_and_dialogue_fit_studio_contract(self):
        answers = {
            "流萤": "AR-26710", "福尔摩斯": "十七级", "华生": "贝克街",
            "伊丽莎白·班纳特": "姐姐简", "爱丽丝": "怀表", "诸葛亮": "西川五十四州", "孙悟空": "唐僧",
        }
        for name in identity.list_presets():
            with self.subTest(name=name):
                card = identity.lookup(name)
                self.assertEqual(json.loads(json.dumps(card)), card)
                self.assertNotIn("aliases", card)
                self.assertIn(card["palette"], ("jade", "amber", "rose", "indigo", "ice", "lilac"))
                self.assertIn(card["archetype"], ("artist", "scholar", "ranger", "engineer",
                                                  "gardener", "storyteller"))
                for field, limit in (("tagline", 60), ("background", 400), ("style", 160),
                                     ("greeting", 200), ("habit", 100)):
                    self.assertTrue(0 < len(card[field]) <= limit, field)
                self.assertRegex(card["style"], "「.+」")
                self.assertTrue(card["values"])
                for pair in card["examples"]:
                    self.assertTrue(pair["user"] and pair["assistant"])
                listen, ask, step, fact = (p["assistant"] for p in card["examples"][:4])
                self.assertNotRegex(listen, "[?？]")
                self.assertEqual(ask.count("？"), 1)
                self.assertRegex(step, r"^[^。]+。[^。]+。$")
                self.assertIn(answers[name], fact)

    def test_edited_copy_never_contaminates_another_lookup(self):
        first = identity.lookup("爱丽丝")
        first["sources"][0]["title"] = "改过的来源"
        first["examples"][0]["assistant"] = "改过的台词"
        identity.list_presets().clear()
        other = identity.lookup("Alice")
        self.assertIn("爱丽丝", identity.list_presets())
        self.assertNotEqual(other["sources"], first["sources"])
        self.assertNotEqual(other["examples"], first["examples"])
