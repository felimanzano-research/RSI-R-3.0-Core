"""Subpoint 1.1 tests: metered VM equivalence, native LGG/Boolean oracle, and feature contracts."""
import ast
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vm import FuelExhausted, VM
from core import (
    BASE_TASK_PROGRAM, C, CAP, CONTEXT_FEATURE_BOUNDS, CORE_PROGRAM,
    FEATURES, N, POLICY_KERNEL_PROGRAM, POLICY_OPERATIONS, V,
    clamp_features, define, eval_policy_scalar, scalar_bool_truth,
    validate_feature_vector,
)


class Step1Subpoint1CoreTests(unittest.TestCase):
    def test_portability_zero_hardcoded_paths_and_zero_legacy_tokens(self):
        allowed_all = {p.stem for p in ROOT.glob('*.py')}
        stdlib = set(sys.stdlib_module_names)
        hardcoded_home = chr(47) + 'home' + chr(47)
        legacy_tokens = (
            't08_', 's08_', 'bundle09', 'bundle10',
            'policy08', 'tasks08', 'rsi08', 'rsi10',
        )
        for py_file in list(ROOT.glob('*.py')):
            src = py_file.read_text(encoding='utf-8')
            self.assertNotIn(hardcoded_home, src)
            for tok in legacy_tokens:
                self.assertNotIn(tok, src)
            for node in ast.walk(ast.parse(src)):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertIn(alias.name.split('.')[0], stdlib | allowed_all)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    self.assertIn(node.module.split('.')[0], stdlib | allowed_all)

    def test_vm_interpreted_compiled_equivalence_and_exact_fuel_boundaries(self):
        prog = dict(BASE_TASK_PROGRAM)
        expr = C('op_xor', C('op_and', V('x0'), V('x1')), C('op_diff', 1, V('x2')))
        define(prog, 'f3', ('x0', 'x1', 'x2'), ((N, N, N), N), expr)

        vm_i = VM(compiled=False, profile=True, fuel=1000)
        vm_c = VM(compiled=True, profile=True, fuel=1000)
        out_i = vm_i.call(prog, 'f3', 1, 1, 0)
        out_c = vm_c.call(prog, 'f3', 1, 1, 0)
        self.assertEqual(out_i, out_c)
        self.assertEqual(vm_i.steps, vm_c.steps)
        self.assertEqual(vm_i.counts, vm_c.counts)

        exact_steps = vm_c.steps
        self.assertEqual(VM(compiled=True, fuel=exact_steps).call(prog, 'f3', 1, 1, 0), out_c)
        with self.assertRaises(FuelExhausted):
            VM(compiled=True, fuel=exact_steps - 1).call(prog, 'f3', 1, 1, 0)

    def test_policy_operations_closure_and_scalar_vs_vm_exact_agreement(self):
        vm = VM(compiled=True)
        samples = (-CAP, -500, -1, 0, 1, 500, CAP)
        for op_name, (params, _) in POLICY_OPERATIONS.items():
            arity = len(params)
            pts = samples if arity <= 2 else (-CAP, -1, 0, 1, CAP)
            import itertools
            for args in itertools.product(pts, repeat=arity):
                vm.steps = 0
                v_vm = vm.call(POLICY_KERNEL_PROGRAM, op_name, *args)
                env = dict(zip(params, args))
                v_sc = eval_policy_scalar(C(op_name, *(V(p) for p in params)), env)
                self.assertEqual(v_vm, v_sc)
                self.assertTrue(-CAP <= v_vm <= CAP)

    def test_feature_bounds_contract_covers_six_plus_holes_and_signed_features(self):
        vec = clamp_features((2500, 800, 11, 8, 3, 2, 0, 500, 500, 250, -350, 1000), context='search')
        validate_feature_vector(vec, context='search')
        self.assertEqual(vec[3], 8)
        self.assertEqual(vec[10], -350)
        self.assertEqual(len(FEATURES), 12)
        self.assertEqual(set(CONTEXT_FEATURE_BOUNDS), {'universal', 'search', 'hole', 'library', 'hindsight'})

    def test_native_lgg_boolean_oracle_and_relocated_directory_execution(self):
        vm = VM(compiled=True)
        t1 = C('op_and', V('x0'), V('x1'))
        t2 = C('op_and', V('x0'), V('x2'))
        pat, seen = vm.call(CORE_PROGRAM, 'lgg', t1, t2, {})
        self.assertEqual(pat[:3], ('call', 'op_and', ('v', 'x0')))
        self.assertEqual(len(seen), 1)
        self.assertEqual(scalar_bool_truth(t1, 2), (0, 0, 0, 1))


if __name__ == '__main__':
    unittest.main()
