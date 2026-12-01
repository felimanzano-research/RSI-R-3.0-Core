"""Subpoint 4.4.b tests: portable CLI (`run`, `ablate`, `audit`), `__main__.py`, exit codes, and relocated execution."""
import ast
from collections import deque
import copy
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

from rsi import ABLATION_PRESETS
from campaign import compute_lineage_digest
from cli import (
    EXIT_FAILURE, EXIT_OK, EXIT_USAGE, build_cli_parser,
    compute_ablation_digest, main,
)

EXPECTED_20_MODULE_DAG = {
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
}


class Step4Subpoint4PartBCLICommandsTests(unittest.TestCase):
    def test_portability_acyclic_dag_and_zero_mutable_globals_in_cli(self):
        pkg_files = {p.name: p for p in ROOT.glob('*.py') if p.name != '__main__.py'}
        self.assertTrue(set(EXPECTED_20_MODULE_DAG).issubset(set(pkg_files)))
        local_stems = {n[:-3] for n in pkg_files}
        stdlib = set(sys.stdlib_module_names)
        hardcoded_home = chr(47) + chr(104) + chr(111) + chr(109) + chr(101) + chr(47)
        legacy_tokens = ('t08_', 's08_', 'bundle09', 'bundle10', 'policy08', 'tasks08', 'rsi08', 'rsi10')
        adj = {s: set() for s in local_stems}
        in_deg = {s: 0 for s in local_stems}

        for fname, fpath in sorted(pkg_files.items()):
            stem = fname[:-3]
            src = fpath.read_text(encoding='utf-8')
            self.assertNotIn(hardcoded_home, src, f'Hardcoded host path in {fname}')
            if stem != 'cli':
                for tok in legacy_tokens:
                    self.assertNotIn(tok, src, f'Legacy token {tok!r} in {fname}')
            deps = set()
            for node in ast.walk(ast.parse(src)):
                if isinstance(node, ast.Name):
                    self.assertNotEqual(node.id, 'MAX_CIRCUIT_PENALTY', f'Penalty constant in {fname}')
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
            if fname in EXPECTED_20_MODULE_DAG:
                self.assertEqual(deps, EXPECTED_20_MODULE_DAG[fname], f'DAG mismatch on {fname}')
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
        self.assertEqual(len(topo), len(local_stems), 'Import cycle detected in rsi_r_2!')

        cli_tree = ast.parse((ROOT / 'cli.py').read_text(encoding='utf-8'))
        for stmt in cli_tree.body:
            if isinstance(stmt, ast.Assign) and isinstance(stmt.value, (ast.List, ast.Dict, ast.Set)):
                self.fail(f'Mutable top-level binding found in cli.py: {ast.unparse(stmt)}')

        self.assertIsNotNone(build_cli_parser())
        self.assertTrue((ROOT / '__main__.py').is_file())

    def test_cli_run_ablate_audit_stdout_and_files_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp_dir = Path(tmp_str)
            camp_file = tmp_dir / 'nested' / 'camp.json'
            mat_file = tmp_dir / 'nested' / 'matrix.json'

            common_argv = [
                '--seed', '44011', '--generations', '1', '--bank-size', '2',
                '--width', '3', '--contract', 'hybrid',
                '--task-budget', '180', '--transfer-budget', '260',
                '--anytime-refine-budget', '40', '--meta-limit', '8',
                '--meta-budget', '120', '--max-evals', '2', '--max-conflicts', '6',
                '--no-verify-vm', '--baseline-max-nodes', '7', '--baseline-max-gates', '3',
                '--held-bu-budget', '500', '--transfer-bu-budget', '700',
                '--held-dag-budget', '700', '--transfer-dag-budget', '900',
            ]

            out_s, err_s = io.StringIO(), io.StringIO()
            rc_run = main(['run', *common_argv, '--ablation', 'full', '--output', str(camp_file)], stdout=out_s, stderr=err_s)
            self.assertEqual(rc_run, EXIT_OK)
            self.assertEqual(err_s.getvalue(), '')
            self.assertTrue(camp_file.is_file())

            camp_doc = json.loads(camp_file.read_text(encoding='utf-8'))
            self.assertEqual(camp_doc['kind'], 'campaign')
            self.assertEqual(camp_doc['lineage_digest'], compute_lineage_digest(camp_doc['campaign']))

            out_s2, err_s2 = io.StringIO(), io.StringIO()
            rc_run_stdout = main(['run', *common_argv, '--ablation', 'full'], stdout=out_s2, stderr=err_s2)
            self.assertEqual(rc_run_stdout, EXIT_OK)
            stdout_camp_doc = json.loads(out_s2.getvalue())
            self.assertEqual(stdout_camp_doc['lineage_digest'], camp_doc['lineage_digest'])

            aud_out, aud_err = io.StringIO(), io.StringIO()
            rc_aud = main(['audit', '--input', str(camp_file), '--require-baselines'], stdout=aud_out, stderr=aud_err)
            self.assertEqual(rc_aud, EXIT_OK)
            aud_rep = json.loads(aud_out.getvalue())
            self.assertTrue(aud_rep['valid'])
            self.assertEqual(aud_rep['kind'], 'campaign')
            self.assertEqual(aud_rep['lineage_digest'], camp_doc['lineage_digest'])
            self.assertGreater(aud_rep['checks'], 150)

            raw_camp_path = tmp_dir / 'raw_camp.json'
            raw_camp_path.write_text(json.dumps(camp_doc['campaign']), encoding='utf-8')
            aud_raw_out = io.StringIO()
            self.assertEqual(main(['audit', '--input', str(raw_camp_path)], stdout=aud_raw_out), EXIT_OK)
            self.assertTrue(json.loads(aud_raw_out.getvalue())['valid'])

            ab_out, ab_err = io.StringIO(), io.StringIO()
            rc_ab = main(
                ['ablate', *common_argv, '--presets', 'full,no_stitch,first_order_only', '--output', str(mat_file)],
                stdout=ab_out, stderr=ab_err,
            )
            self.assertEqual(rc_ab, EXIT_OK)
            self.assertEqual(ab_err.getvalue(), '')
            mat_doc = json.loads(mat_file.read_text(encoding='utf-8'))
            self.assertEqual(mat_doc['kind'], 'ablation_matrix')
            self.assertEqual(mat_doc['presets'], ['full', 'no_stitch', 'first_order_only'])
            self.assertEqual(mat_doc['matrix_digest'], compute_ablation_digest(mat_doc['matrix']))

            ab_aud_out, ab_aud_err = io.StringIO(), io.StringIO()
            rc_ab_aud = main(['audit', '--input', str(mat_file), '--require-baselines'], stdout=ab_aud_out, stderr=ab_aud_err)
            self.assertEqual(rc_ab_aud, EXIT_OK)
            ab_aud_rep = json.loads(ab_aud_out.getvalue())
            self.assertTrue(ab_aud_rep['valid'])
            self.assertEqual(ab_aud_rep['kind'], 'ablation_matrix')
            self.assertEqual(ab_aud_rep['matrix_digest'], mat_doc['matrix_digest'])

            tampered_path = tmp_dir / 'tampered.json'
            tampered_doc = copy.deepcopy(camp_doc)
            tampered_doc['campaign']['lineage_digest'] = '0' * 64
            tampered_path.write_text(json.dumps(tampered_doc), encoding='utf-8')
            t_out, t_err = io.StringIO(), io.StringIO()
            self.assertEqual(main(['audit', '--input', str(tampered_path)], stdout=t_out, stderr=t_err), EXIT_FAILURE)
            self.assertIn('error:', t_err.getvalue())

            u_out, u_err = io.StringIO(), io.StringIO()
            self.assertEqual(main(['unknown_subcmd'], stdout=u_out, stderr=u_err), EXIT_USAGE)
            u2_out, u2_err = io.StringIO(), io.StringIO()
            self.assertEqual(main(['ablate', '--presets', 'bad_preset'], stdout=u2_out, stderr=u2_err), EXIT_FAILURE)

    def test_relocated_package_execution_and_python_m_entrypoint(self):
        with tempfile.TemporaryDirectory() as reloc_tmp:
            reloc_pkg = Path(reloc_tmp) / 'rsi_r_2'
            shutil.copytree(ROOT, reloc_pkg, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
            proc = subprocess.run(
                [
                    sys.executable, '-B', '-m', 'rsi_r_2', 'run',
                    '--seed', '44019', '--generations', '1', '--bank-size', '2',
                    '--width', '3', '--contract', 'hybrid',
                    '--task-budget', '140', '--transfer-budget', '200',
                    '--anytime-refine-budget', '30', '--meta-limit', '6',
                    '--meta-budget', '90', '--max-evals', '2',
                    '--no-verify-vm', '--no-holdout',
                ],
                cwd=str(reloc_tmp), capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc.returncode, EXIT_OK, proc.stderr)
            parsed = json.loads(proc.stdout)
            self.assertEqual(parsed['kind'], 'campaign')
            self.assertEqual(parsed['metrics']['ablation_name'], 'full')
            self.assertEqual(len(ABLATION_PRESETS), 7)


if __name__ == '__main__':
    unittest.main()
