"""R-2.1 epistemic and candidate diagnostics regression tests."""
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from task_families import banks, solver_view, identifiability, fully_specified_task
from rsi import RSIConfig
from campaign import run_campaign, audit_campaign, compute_lineage_digest
from cli import LEGACY_FORBIDDEN_TOKENS, verify_package_architecture


class DiagnosticsTests(unittest.TestCase):
    def test_paired_contracts_and_identifiability(self):
        kw = dict(seed=60332, generation=0, count=6, width=3)
        hybrid = banks(**kw, contract='hybrid')
        mcsp = banks(**kw, contract='mcsp')
        for split in hybrid:
            for partial, full in zip(hybrid[split], mcsp[split]):
                self.assertEqual(partial['expected'], full['expected'])
                view = solver_view(partial)
                d = identifiability(view, catalog_max_depth=3)
                self.assertEqual(d['unrestricted_completions'], 2**d['hidden'])
                self.assertGreaterEqual(d['catalog_completions'], 1)
                self.assertFalse(d['unrestricted_identifiable'])
                self.assertEqual(identifiability(solver_view(full))['unrestricted_completions'], 1)
                self.assertEqual(identifiability(solver_view(fully_specified_task(partial)))['hidden'], 0)
                # Flip hidden labels and prove diagnosis unchanged.
                changed = copy.deepcopy(partial)
                changed['expected'] = tuple(b if (view['observed_mask'] >> i) & 1 else 1-b
                                             for i,b in enumerate(partial['expected']))
                self.assertEqual(view, solver_view(changed))
                self.assertEqual(d, identifiability(solver_view(changed), catalog_max_depth=3))
                with self.assertRaises(ValueError):
                    identifiability(partial)

    def test_candidate_telemetry_and_audit(self):
        cfg = RSIConfig(seed=60332, generations=1, bank_size=2, task_budget=160,
                        transfer_budget=240, meta_budget=90, meta_limit=6, max_evals=2)
        rec = json.loads(json.dumps(run_campaign(cfg, include_baselines=False).record()))
        g = rec['generations'][0]
        stats = g['meta_search']['search_stats']
        diag = stats['candidate_diagnostics']
        self.assertGreater(len(diag['closed_events']), 0)
        self.assertEqual(len(diag['dispositions']), stats['completed'])
        self.assertGreater(g['learning_cost']['cpu_ns'], 0)
        self.assertLessEqual(g['learning_cost']['cpu_ns'], g['cpu_ns'])
        self.assertGreater(audit_campaign(rec), 0)
        bad = copy.deepcopy(rec)
        bad['generations'][0]['meta_search']['search_stats']['candidate_diagnostics']['closed_events'][0]['nodes'] += 1
        bad['lineage_digest'] = compute_lineage_digest(bad)
        with self.assertRaises(ValueError):
            audit_campaign(bad)
        changed = copy.deepcopy(rec)
        changed['generations'][0]['learning_cost']['cpu_ns'] += 123
        self.assertEqual(compute_lineage_digest(changed), rec['lineage_digest'])

    def test_blacklist_still_exact(self):
        self.assertEqual(len(LEGACY_FORBIDDEN_TOKENS), 8)
        self.assertTrue(verify_package_architecture()['acyclic'])
