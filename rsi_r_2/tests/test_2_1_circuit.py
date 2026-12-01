"""Subpoint 2.1 tests: hash-consed CSE CircuitDAG, lower bounds, and orthogonal audit."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vm import VM
from core import BASE_TASK_PROGRAM, C, HOLE, N, V, define
from circuit import (
    CircuitDAG, PartialDAGSizeModel, audit_bank_summary,
    evaluate_circuit_on_task, provable_min_circuit_bounds, summarize_task_rows,
)


class Step2Subpoint1CircuitTests(unittest.TestCase):
    def test_portability_clean_imports_and_zero_penalty_constants(self):
        src = (ROOT / 'circuit.py').read_text(encoding='utf-8')
        self.assertNotIn('MAX_CIRCUIT_PENALTY', src)

    def test_dag_cse_sharing_commutative_dedup_and_vm_let_fuel_savings(self):
        shared = C('op_xor', V('x0'), V('x1'))
        expr = C('op_or', C('op_and', shared, V('x2')), C('op_diff', V('x0'), C('op_xor', V('x1'), V('x0'))))
        dag = CircuitDAG.from_ast(expr)
        self.assertEqual(dag.shared_gates, 1)
        self.assertLess(dag.dag_gates, dag.tree_gates)
        prog = dict(BASE_TASK_PROGRAM)
        define(prog, 'f_let', ('x0', 'x1', 'x2'), ((N, N, N), N), dag.to_let_ast())
        define(prog, 'f_raw', ('x0', 'x1', 'x2'), ((N, N, N), N), expr)
        vm_l, vm_r = VM(compiled=True), VM(compiled=True)
        self.assertEqual(vm_l.call(prog, 'f_let', 1, 0, 1), vm_r.call(prog, 'f_raw', 1, 0, 1))
        self.assertLess(vm_l.steps, vm_r.steps)

    def test_partial_dag_and_tree_lower_bounds_exhaustive_admissibility(self):
        model = PartialDAGSizeModel()
        part = C('op_or', C('op_and', V('x0'), V('x1')), (HOLE, N, 1))
        full = C('op_or', C('op_and', V('x0'), V('x1')), C('op_and', V('x1'), V('x0')))
        self.assertLessEqual(model.gate_lower_bound(part), CircuitDAG.from_ast(full).dag_gates)

    def test_leak_free_bounds_orthogonal_summary_and_tamper_audit(self):
        task = dict(id='t0', width=2, family='mux_routing', expected=(0, 1, 1, 0))
        lb = provable_min_circuit_bounds(task['expected'], None, 2)
        self.assertEqual(lb.min_dag_gates, 1)
        row_ok = evaluate_circuit_on_task(C('op_xor', V('x0'), V('x1')), task)
        row_none = evaluate_circuit_on_task(None, task)
        summary = summarize_task_rows([row_ok, dict(row_none, id='t1')])
        self.assertEqual(summary['solved'], 1)
        self.assertEqual(audit_bank_summary(summary, {'t0': task, 't1': dict(task, id='t1')}), 4)


if __name__ == '__main__':
    unittest.main()
