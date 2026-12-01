"""Subpoint 4.4.c tests: `selftest`, relocated clean-tempdir CLI verification, zero residuals, and final 21-file DAG closure."""
import ast
from collections import deque
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cli import (
    EXIT_OK, ISOLATED_SYNTH_MODULES, main, run_selftest,
    verify_package_architecture,
)

FINAL_23_MODULE_DAG = {
    'contextual_memory.py': {'algebra', 'core', 'policy', 'resource_meter', 'stitch'},
    'productivity_assay.py': {'stitch', 'core', 'policy', 'resource_meter', 'tasks'},
    'phase_law.py': set(),
    'resource_meter.py': set(),
    'meta_frontier.py': set(), 'meta_selection.py': set(),
    '__init__.py': set(), 'vm.py': {'resource_meter'}, 'core.py': {'resource_meter', 'vm'}, 'qf_lia.py': {'resource_meter', 'core'},
    'algebra.py': {'resource_meter', 'vm', 'core', 'qf_lia'}, 'probe_bank.py': {'resource_meter', 'vm', 'core', 'qf_lia'},
    'meta_cegar.py': {'resource_meter', 'core', 'qf_lia', 'probe_bank'}, 'circuit.py': {'resource_meter', 'vm', 'core'},
    'task_families.py': {'core', 'circuit'}, 'baselines.py': {'core', 'circuit', 'task_families'},
    'reachability.py': {'resource_meter', 'core'}, 'search.py': {'resource_meter', 'core', 'meta_frontier'}, 'policy.py': {'vm', 'core', 'meta_cegar'},
    'stitch.py': {'resource_meter', 'vm', 'core', 'qf_lia', 'algebra', 'meta_cegar', 'circuit', 'task_families', 'reachability', 'search', 'policy'},
    'tasks.py': {'resource_meter', 'core', 'circuit', 'task_families', 'reachability', 'search', 'policy', 'stitch', 'contextual_memory'},
    'hindsight.py': {'core', 'qf_lia', 'probe_bank', 'policy', 'stitch', 'tasks'},
    'meta_search.py': {'productivity_assay', 'resource_meter', 'core', 'meta_cegar', 'task_families', 'search', 'policy', 'stitch', 'tasks', 'hindsight', 'meta_frontier', 'meta_selection'},
    'rsi.py': {'productivity_assay', 'resource_meter', 'core', 'meta_cegar', 'task_families', 'circuit', 'policy', 'stitch', 'tasks', 'meta_search'},
    'campaign.py': {'productivity_assay', 'resource_meter', 'core', 'meta_cegar', 'circuit', 'baselines', 'policy', 'stitch', 'tasks', 'meta_search', 'rsi'},
    'cli.py': {'policy', 'stitch', 'rsi', 'campaign'},
    '__main__.py': {'cli'},
}


def _snapshot_tree(root_dir):
    return sorted(
        str(p.relative_to(root_dir))
        for p in root_dir.rglob('*')
        if '__pycache__' not in p.parts and p.suffix != '.pyc'
    )


class Step4Subpoint4PartCClosureTests(unittest.TestCase):
    def test_final_21_module_acyclic_dag_and_package_wide_hygiene(self):
        pkg_files = {p.name: p for p in ROOT.glob('*.py')}
        self.assertEqual(set(pkg_files), set(FINAL_23_MODULE_DAG))

        arch = verify_package_architecture(ROOT)
        self.assertTrue(arch['acyclic'])
        self.assertTrue(arch['clean_hygiene'])
        self.assertEqual(arch['module_count'], 27)
        self.assertEqual(arch['isolated_modules'], list(ISOLATED_SYNTH_MODULES))

        local_stems = {n[:-3] for n in pkg_files}
        stdlib = set(sys.stdlib_module_names)
        hardcoded_home = chr(47) + chr(104) + chr(111) + chr(109) + chr(101) + chr(47)
        adj = {s: set() for s in local_stems}
        in_deg = {s: 0 for s in local_stems}

        for fname, fpath in sorted(pkg_files.items()):
            stem = fname[:-3]
            src = fpath.read_text(encoding='utf-8')
            self.assertNotIn(hardcoded_home, src)
            deps = set()
            for node in ast.walk(ast.parse(src)):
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
            self.assertEqual(deps, FINAL_23_MODULE_DAG[fname], f'DAG mismatch on {fname}')
            for d in deps:
                adj[d].add(stem)
                in_deg[stem] += 1

        q = deque(sorted(s for s, d in in_deg.items() if d == 0))
        topo = []
        while q:
            u = q.popleft()
            topo.append(u)
            for v in sorted(adj[u]):
                in_deg[v] -= 1
                if in_deg[v] == 0:
                    q.append(v)
        self.assertEqual(len(topo), 27)

        test_files = sorted((ROOT / 'tests').glob('test_*.py'))
        self.assertGreaterEqual(len(test_files), 35)
        for tf in test_files:
            tsrc = tf.read_text(encoding='utf-8')
            self.assertNotIn(hardcoded_home, tsrc, f'Hardcoded host path in {tf.name}')
            for node in ast.walk(ast.parse(tsrc)):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertIn(alias.name.split('.')[0], stdlib | local_stems)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    self.assertIn(node.module.split('.')[0], stdlib | local_stems)

    def test_selftest_api_and_cli_subcommand_leave_zero_residuals(self):
        before_root = _snapshot_tree(ROOT)
        rep_api = run_selftest(seed=44991, run_tests=False, verify_vm=False)
        self.assertTrue(rep_api['valid'])
        self.assertEqual(rep_api['kind'], 'selftest')
        self.assertGreater(rep_api['campaign_checks'], 100)
        self.assertGreater(rep_api['ablation_checks'], 50)
        self.assertIsNone(rep_api['unittest'])

        out_buf, err_buf = io.StringIO(), io.StringIO()
        rc = main(['selftest', '--seed', '44991'], stdout=out_buf, stderr=err_buf)
        self.assertEqual(rc, EXIT_OK)
        self.assertEqual(err_buf.getvalue(), '')
        rep_cli = json.loads(out_buf.getvalue())
        self.assertTrue(rep_cli['valid'])
        self.assertEqual(rep_cli['campaign_digest'], rep_api['campaign_digest'])
        self.assertEqual(rep_cli['ablation_digest'], rep_api['ablation_digest'])

        self.assertEqual(_snapshot_tree(ROOT), before_root)

    def test_relocated_tempdir_subprocess_cli_end_to_end_with_zero_package_residuals(self):
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp_root = Path(tmp_str)
            reloc_pkg = tmp_root / 'rsi_r_2'
            out_dir = tmp_root / 'artifacts'
            out_dir.mkdir()
            shutil.copytree(ROOT, reloc_pkg, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
            pkg_before = _snapshot_tree(reloc_pkg)

            def run_mod(*cli_args):
                return subprocess.run(
                    [sys.executable, '-B', '-m', 'rsi_r_2', *cli_args],
                    cwd=str(tmp_root), capture_output=True, text=True, check=False,
                )

            p_self = run_mod('selftest', '--seed', '44995')
            self.assertEqual(p_self.returncode, EXIT_OK, p_self.stderr)
            self_doc = json.loads(p_self.stdout)
            self.assertTrue(self_doc['valid'])
            self.assertEqual(self_doc['architecture']['module_count'], 27)

            camp_path = out_dir / 'camp.json'
            p_run = subprocess.run(
                [
                    sys.executable, '-B', str(reloc_pkg / 'cli.py'), 'run',
                    '--seed', '44996', '--generations', '1', '--bank-size', '2',
                    '--width', '3', '--contract', 'hybrid',
                    '--task-budget', '150', '--transfer-budget', '220',
                    '--anytime-refine-budget', '35', '--meta-limit', '6',
                    '--meta-budget', '90', '--max-evals', '2',
                    '--no-verify-vm', '--baseline-max-nodes', '7', '--baseline-max-gates', '3',
                    '--held-bu-budget', '400', '--transfer-bu-budget', '600',
                    '--held-dag-budget', '600', '--transfer-dag-budget', '800',
                    '--output', str(camp_path),
                ],
                cwd=str(tmp_root), capture_output=True, text=True, check=False,
            )
            self.assertEqual(p_run.returncode, EXIT_OK, p_run.stderr)
            self.assertTrue(camp_path.is_file())

            p_aud = run_mod('audit', '--input', str(camp_path), '--require-baselines')
            self.assertEqual(p_aud.returncode, EXIT_OK, p_aud.stderr)
            self.assertTrue(json.loads(p_aud.stdout)['valid'])

            mat_path = out_dir / 'ablation.json'
            p_ab = run_mod(
                'ablate', '--seed', '44996', '--generations', '1', '--bank-size', '2',
                '--width', '3', '--contract', 'hybrid',
                '--task-budget', '150', '--transfer-budget', '220',
                '--anytime-refine-budget', '35', '--meta-limit', '6',
                '--meta-budget', '90', '--max-evals', '2',
                '--no-verify-vm', '--no-holdout',
                '--presets', 'full,no_stitch,first_order_only',
                '--output', str(mat_path),
            )
            self.assertEqual(p_ab.returncode, EXIT_OK, p_ab.stderr)
            p_ab_aud = run_mod('audit', '--input', str(mat_path))
            self.assertEqual(p_ab_aud.returncode, EXIT_OK, p_ab_aud.stderr)
            ab_aud_doc = json.loads(p_ab_aud.stdout)
            self.assertTrue(ab_aud_doc['valid'])
            self.assertEqual(ab_aud_doc['kind'], 'ablation_matrix')

            self.assertEqual(_snapshot_tree(reloc_pkg), pkg_before)


if __name__ == '__main__':
    unittest.main()
