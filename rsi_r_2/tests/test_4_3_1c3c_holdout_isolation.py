"""Subpoint 4.3.1.c3c tests: counterfactual physical isolation of `held` & `transfer` across generations."""
import ast
from collections import deque
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import C, V
from circuit import verify_task_mask_hygiene
from task_families import (
    banks, macro_mux, make_bank, stratified_inductive_mask, uses_inductive,
)
from policy import ANCESTOR, MDL_REFERENCE_POLICY, OCCAM_SEMANTIC_POLICY, Policy
from stitch import audit_dual_library
from tasks import audit_evaluation
from meta_search import audit_meta_search
from rsi import (
    LineageEntry, RSIConfig, evolve_generation, verify_lineage_chain,
)


EXPECTED_18_MODULE_DAG = {
    '__init__.py': set(),
    'vm.py': {'resource_meter'},
    'core.py': {'resource_meter', 'vm'},
    'qf_lia.py': {'resource_meter', 'core'},
    'algebra.py': {'resource_meter', 'vm', 'core', 'qf_lia'},
    'probe_bank.py': {'resource_meter', 'vm', 'core', 'qf_lia'},
    'meta_cegar.py': {'resource_meter', 'core', 'qf_lia', 'probe_bank'},
    'circuit.py': {'resource_meter', 'vm', 'core'},
    'task_families.py': {'core', 'circuit'},
    'baselines.py': {'core', 'circuit', 'task_families'},
    'reachability.py': {'resource_meter', 'core'},
    'search.py': {'resource_meter', 'core', 'meta_frontier'},
    'policy.py': {'vm', 'core', 'meta_cegar'},
    'stitch.py': {'resource_meter', 
        'vm', 'core', 'qf_lia', 'algebra', 'meta_cegar',
        'circuit', 'task_families', 'reachability', 'search', 'policy',
    },
    'tasks.py': {'resource_meter', 
        'core', 'circuit', 'task_families', 'reachability',
        'search', 'policy', 'stitch',
     'contextual_memory'},
    'hindsight.py': {
        'core', 'qf_lia', 'probe_bank', 'policy', 'stitch', 'tasks',
    },
    'meta_search.py': {'productivity_assay', 
        'resource_meter', 'core', 'meta_cegar', 'task_families', 'search',
        'policy', 'stitch', 'tasks', 'hindsight', 'meta_frontier', 'meta_selection',
    },
    'rsi.py': {'productivity_assay', 'resource_meter', 
        'core', 'meta_cegar', 'task_families', 'circuit',
        'policy', 'stitch', 'tasks', 'meta_search',
    },
}


def _strip_timing(obj):
    if isinstance(obj, dict):
        return {
            k: (0 if k in ('cpu_ns', 'scheduler_cpu_ns') else _strip_timing(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_strip_timing(x) for x in obj]
    if isinstance(obj, tuple):
        return tuple(_strip_timing(x) for x in obj)
    return obj


def _flip_hidden_rows(task_list):
    """Invert 100% of hidden rows (`~observed_mask`) while keeping `solver_view(task)` identical."""
    out = copy.deepcopy(task_list)
    for t in out:
        obs_m = t.get('observed_mask')
        if obs_m is not None:
            t['expected'] = tuple(
                bit if ((obs_m >> idx) & 1) else (1 - bit)
                for idx, bit in enumerate(t['expected'])
            )
            verify_task_mask_hygiene(t)
    return out


def _complement_entire_holdout_split(task_list, seed_tag, forbidden_tts=()):
    """Replace BOTH visible AND hidden truth-table bits (`1 - b`) on a holdout split.

    Recomputes clean `observed_mask` and `visible_expected` when inductive so even
    `solver_view(task)` is completely different from the original holdout task!
    """
    forbidden = {tuple(int(x) for x in tt) for tt in forbidden_tts}
    out = []
    for idx, orig in enumerate(task_list):
        t = copy.deepcopy(orig)
        w = int(t['width'])
        comp_tt = tuple(1 - int(b) for b in t['expected'])
        if comp_tt in forbidden:
            raise AssertionError('Complemented holdout truth table collided with dev/val')
        t['expected'] = comp_tt
        if uses_inductive(t['contract']):
            omask, vis = stratified_inductive_mask(comp_tt, w, f'cf:{seed_tag}:{idx}')
            t['observed_mask'] = omask
            t['visible_expected'] = vis
        verify_task_mask_hygiene(t)
        out.append(t)
    return out


class Step4Subpoint3Part1c3cHoldoutIsolationTests(unittest.TestCase):
    def test_acyclic_18_module_dag_and_zero_baseline_leakage(self):
        pkg_files = {p.name: p for p in ROOT.glob('*.py')}
        self.assertTrue(set(EXPECTED_18_MODULE_DAG).issubset(set(pkg_files)))

        local_stems = {n[:-3] for n in pkg_files}
        stdlib = set(sys.stdlib_module_names)
        hardcoded_home = chr(47) + 'home' + chr(47)
        legacy_tokens = (
            't08_', 's08_', 'bundle09', 'bundle10',
            'policy08', 'tasks08', 'rsi08', 'rsi10',
        )

        adj = {s: set() for s in local_stems}
        in_deg = {s: 0 for s in local_stems}

        for fname, fpath in sorted(pkg_files.items()):
            stem = fname[:-3]
            src = fpath.read_text(encoding='utf-8')
            self.assertNotIn(hardcoded_home, src, f'Hardcoded path in {fname}')
            for tok in legacy_tokens:
                self.assertNotIn(tok, src, f'Legacy token {tok!r} in {fname}')

            deps = set()
            for node in ast.walk(ast.parse(src)):
                if isinstance(node, ast.Name):
                    self.assertNotEqual(node.id, 'MAX_CIRCUIT_PENALTY', f'Penalty mixing in {fname}')
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split('.')[0]
                        self.assertIn(top, stdlib | local_stems)
                        if top in local_stems and top != stem:
                            deps.add(top)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split('.')[0]
                    self.assertIn(top, stdlib | local_stems)
                    if top in local_stems and top != stem:
                        deps.add(top)

            if fname in EXPECTED_18_MODULE_DAG:
                self.assertEqual(deps, EXPECTED_18_MODULE_DAG[fname], f'DAG mismatch on {fname}')
            for d in deps:
                adj[d].add(stem)
                in_deg[stem] += 1

        # Kahn's topological sort across all 18 modules
        q = deque(sorted(s for s, d in in_deg.items() if d == 0))
        topo = []
        while q:
            u = q.popleft()
            topo.append(u)
            for v in sorted(adj[u]):
                in_deg[v] -= 1
                if in_deg[v] == 0:
                    q.append(v)
        self.assertEqual(len(topo), len(local_stems), 'Cycle detected in RSI-R-2.0 DAG!')

        # Zero synthesizer / meta-learner dependency on `baselines.py` in Subpoint 4.3.1
        for synth_mod in (
            'reachability.py', 'search.py', 'policy.py', 'stitch.py',
            'tasks.py', 'hindsight.py', 'meta_search.py', 'rsi.py',
        ):
            self.assertNotIn('baselines', EXPECTED_18_MODULE_DAG[synth_mod])

    def test_multi_generation_total_counterfactual_holdout_isolation(self):
        """Prove total physical isolation across `g = 0 -> g = 1` with `evaluate_holdout=True`.

        World A (`clean`): authentic `banks(seed, g)` for `g = 0, 1`.
        World B (`counterfactual`):
          - 100% of hidden rows inverted in `development` and `validation` for BOTH `g = 0, 1`.
          - 100% of BOTH visible AND hidden rows replaced (`1 - b`) in `held` (w=3) and `transfer` (w=4).
        Any leak of holdout tasks (even via `solver_view`!) into policy selection, Hindsight
        conflicts, `dev_corpus`, or Stitch library evolution in `g = 0` would alter `g = 0` or `g = 1`!
        """
        cfg = RSIConfig(
            seed=60332,
            generations=2,
            bank_size=3,
            width=3,
            contract='hybrid',
            task_budget=300,
            transfer_budget=450,
            anytime_refine_budget=55,
            meta_limit=14,
            meta_budget=220,
            max_evals=4,
            max_conflicts=10,
            min_resolve_ratio=0.35,
            verify_vm=False,
        )

        b0_clean = banks(cfg.seed, 0, cfg.bank_size, cfg.width, max_depth=3, contract='hybrid')
        b1_clean = banks(cfg.seed, 1, cfg.bank_size, cfg.width, max_depth=3, contract='hybrid')

        # Holdout constancy invariant across generations (`g = 0` vs `g = 1`)
        self.assertEqual(b0_clean['held'], b1_clean['held'])
        self.assertEqual(b0_clean['transfer'], b1_clean['transfer'])
        self.assertNotEqual(b0_clean['development'], b1_clean['development'])
        self.assertNotEqual(b0_clean['validation'], b1_clean['validation'])

        all_train_tts = [
            t['expected']
            for t in (
                b0_clean['development'] + b0_clean['validation']
                + b1_clean['development'] + b1_clean['validation']
            )
        ]
        cf_held = _complement_entire_holdout_split(b0_clean['held'], 'h60332', forbidden_tts=all_train_tts)
        cf_trans = _complement_entire_holdout_split(b0_clean['transfer'], 't60332')

        b0_cf = dict(
            development=_flip_hidden_rows(b0_clean['development']),
            validation=_flip_hidden_rows(b0_clean['validation']),
            held=cf_held,
            transfer=cf_trans,
        )
        b1_cf = dict(
            development=_flip_hidden_rows(b1_clean['development']),
            validation=_flip_hidden_rows(b1_clean['validation']),
            held=cf_held,
            transfer=cf_trans,
        )

        # World A: Generation 0 -> Generation 1
        g0_a = evolve_generation(0, ANCESTOR, config=cfg, task_banks=b0_clean, evaluate_holdout=True)
        g1_a = evolve_generation(
            1, g0_a.policy,
            config=cfg.with_overrides(meta_limit=8, meta_budget=140, max_evals=2),
            dual_library=g0_a.dual_library,
            policy_archive=g0_a.policy_archive,
            dev_corpus=g0_a.dev_corpus,
            task_banks=b1_clean,
            evaluate_holdout=True,
        )

        # World B: Generation 0 -> Generation 1 on counterfactual hidden-flipped + scrambled holdouts
        g0_b = evolve_generation(0, ANCESTOR, config=cfg, task_banks=b0_cf, evaluate_holdout=True)
        g1_b = evolve_generation(
            1, g0_b.policy,
            config=cfg.with_overrides(meta_limit=8, meta_budget=140, max_evals=2),
            dual_library=g0_b.dual_library,
            policy_archive=g0_b.policy_archive,
            dev_corpus=g0_b.dev_corpus,
            task_banks=b1_cf,
            evaluate_holdout=True,
        )

        self.assertTrue(g0_a.accepted)
        self.assertEqual(g0_a.bank_ids['held'], g1_a.bank_ids['held'])
        self.assertEqual(g0_a.bank_ids['transfer'], g1_a.bank_ids['transfer'])

        # Verify bit-for-bit identity of ALL learned state & observational traces across BOTH generations!
        for ga, gb in ((g0_a, g0_b), (g1_a, g1_b)):
            self.assertEqual(ga.policy, gb.policy)
            self.assertEqual(ga.dual_library, gb.dual_library)
            self.assertEqual(ga.policy_archive, gb.policy_archive)
            self.assertEqual(ga.dev_corpus, gb.dev_corpus)
            self.assertEqual(ga.lineage_entry, gb.lineage_entry)

            ra = _strip_timing(ga.record())
            rb = _strip_timing(gb.record())
            for learned_key in (
                'policy', 'dual_library', 'policy_archive', 'dev_corpus',
                'lineage_entry', 'meta_search', 'library_step',
                'development_obs', 'validation_obs',
            ):
                self.assertEqual(ra[learned_key], rb[learned_key], f'Leak detected in {learned_key}!')

            # Ex-post holdouts WERE genuinely evaluated on their respective World A vs World B tasks!
            self.assertNotEqual(
                [r['term'] for r in ga.held_summary['rows']],
                [r['term'] for r in gb.held_summary['rows']],
            )

        root = LineageEntry.root_for_policy(ANCESTOR)
        self.assertEqual(verify_lineage_chain((root, g0_a.lineage_entry, g1_a.lineage_entry)), 3)

        # Independent audit on Generation 1 JSON record
        rec1_json = json.loads(json.dumps(g1_a.record()))
        self.assertGreater(
            audit_meta_search(
                rec1_json['meta_search'], b1_clean['development'], b1_clean['validation'],
                library_record=rec1_json['dual_library'],
            ),
            0,
        )
        self.assertGreater(
            audit_evaluation(rec1_json['held'], b1_clean['held'], library_record=rec1_json['dual_library']),
            10,
        )
        self.assertGreater(
            audit_evaluation(rec1_json['transfer'], b1_clean['transfer'], library_record=rec1_json['dual_library']),
            10,
        )

    def test_stitch_dual_library_and_mabs_compression_isolated_from_holdouts(self):
        """Verify simultaneous `abs_0` + `mabs_0` Stitch evolution with `evaluate_holdout=True`
        remains 100% invariant when `held` and `transfer` are completely complemented!
        """
        mux_corpus = (
            macro_mux(C('op_xor', V('x0'), V('x1')), V('x2'), V('x0')),
            macro_mux(C('op_xor', V('x1'), V('x2')), V('x0'), V('x1')),
            macro_mux(C('op_xor', V('x0'), V('x2')), V('x1'), V('x2')),
        )
        hinge = lambda a, b: C('p_ifpos', C('p_sub', a, b), C('p_sub', a, b), 0)
        pol_active = Policy(
            queue=OCCAM_SEMANTIC_POLICY.queue,
            hole=OCCAM_SEMANTIC_POLICY.hole,
            prune=hinge(V('refuted'), 0),
            library=MDL_REFERENCE_POLICY.library,
            hindsight=0,
            meta_queue=C('p_sub', V('cost'), hinge(V('gain'), V('refuted'))),
        )
        pol_peer = Policy(
            queue=C('p_add', V('cost'), hinge(V('residual'), V('matched'))),
            hole=0,
            prune=V('refuted'),
            library=MDL_REFERENCE_POLICY.library,
            hindsight=0,
            meta_queue=V('cost'),
        )

        w3_pool = make_bank(43122, count=5, width=3, family='mux_routing', max_depth=3, contract='mcsp')
        dev_b = w3_pool[:1]
        val_b = w3_pool[1:3]
        held_a = w3_pool[3:5]
        trans_a = make_bank(43123, count=2, width=4, family='mux_routing', max_depth=3, contract='mcsp')

        held_b_cf = _complement_entire_holdout_split(
            held_a, 'mcsp_h', forbidden_tts=[t['expected'] for t in dev_b + val_b]
        )
        trans_b_cf = _complement_entire_holdout_split(trans_a, 'mcsp_t')

        cfg = RSIConfig(
            seed=43122,
            bank_size=2,
            width=3,
            family='mux_routing',
            contract='mcsp',
            task_budget=300,
            transfer_budget=450,
            anytime_refine_budget=60,
            meta_limit=4,
            meta_budget=50,
            max_evals=1,
            verify_vm=True,
        )

        res_a = evolve_generation(
            0, pol_active,
            config=cfg,
            policy_archive=(pol_active, pol_peer),
            dev_corpus=mux_corpus,
            development_bank=dev_b,
            validation_bank=val_b,
            held_bank=held_a,
            transfer_bank=trans_a,
            roots_override=(pol_active.body,),
            evaluate_holdout=True,
        )
        res_b = evolve_generation(
            0, pol_active,
            config=cfg,
            policy_archive=(pol_active, pol_peer),
            dev_corpus=mux_corpus,
            development_bank=dev_b,
            validation_bank=val_b,
            held_bank=held_b_cf,
            transfer_bank=trans_b_cf,
            roots_override=(pol_active.body,),
            evaluate_holdout=True,
        )

        # Both `abs_0` (task MUX) and `mabs_0` (policy hinge) admitted & compressed identically!
        self.assertEqual(res_a.library_step.admitted_task, ('abs_0',))
        self.assertEqual(res_a.library_step.admitted_meta, ('mabs_0',))
        self.assertEqual(res_a.promotion_kind, 'library_compressed')
        self.assertEqual(res_a.policy, res_b.policy)
        self.assertEqual(res_a.dual_library, res_b.dual_library)
        self.assertEqual(res_a.dev_corpus, res_b.dev_corpus)
        self.assertEqual(res_a.lineage_entry, res_b.lineage_entry)
        self.assertGreater(audit_dual_library(res_a.dual_library.record()), 20)


if __name__ == '__main__':
    unittest.main()
