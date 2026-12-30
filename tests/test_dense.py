import json
import unittest
from evaluation import dense_preference as d


class DenseAudit(unittest.TestCase):
    def test_stable_ties_do_not_use_position(self):
        query = "query"
        result = []
        for texts in (["a","b","c"],["c","b","a"]):
            idx = d.order([0,0,0],[d.corpus.tie_order(query, s) for s in texts])
            result.append([texts[i] for i in idx])
        self.assertEqual(*result)

    def test_counts_against_lexical_reference(self):
        dense = json.loads(d.REPORT.read_text(encoding="utf8"))
        orig = json.loads(d.corpus.OUTPUT.read_text(encoding="utf8"))
        self.assertEqual(dense["data_hash"],orig["file_set_sha256"])
        for name,pool in dense["pools"].items():
            for view,stats in pool.items():
                r = stats["total"]
                self.assertEqual(r["n"],733)
                self.assertEqual(len(stats["by_topic"]),16)
                self.assertEqual(r["word_hit5"],orig["splits"]["test"][name][view]["summary"]["word_bm25"]["hit5"])
                self.assertEqual(r["dense_hit5"]-r["word_hit5"],r["fixed5"]-r["broken5"])
                self.assertEqual(r["mcq_dense"]-r["mcq_word"],r["mcq_fixed"]-r["mcq_broken"])
                for k,val in r.items():
                    self.assertEqual(val,sum(x[k] for x in stats["by_topic"].values()))
