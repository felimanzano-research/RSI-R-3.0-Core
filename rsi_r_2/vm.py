"""Self-contained metered functional S-expression Virtual Machine (Point 1.1).

Guarantees exact step-count and value equivalence between interpreted (`compiled=False`)
and closure-compiled (`compiled=True`) execution modes with strict fuel enforcement.
"""
from resource_meter import charge


class FuelExhausted(RuntimeError):
    """Raised when a metered `VM` call exceeds its configured node-step fuel."""


def _strict_eq(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, tuple):
        return len(a) == len(b) and all(_strict_eq(x, y) for x, y in zip(a, b))
    return a == b


def _exec_builtin(op, vals):
    if op == 'add':
        return vals[0] + vals[1]
    if op == 'sub':
        return vals[0] - vals[1]
    if op == 'mul':
        return vals[0] * vals[1]
    if op == 'lt':
        return vals[0] < vals[1]
    if op == 'le':
        return vals[0] <= vals[1]
    if op == 'eq':
        return _strict_eq(vals[0], vals[1])
    if op == 'not':
        return not vals[0]
    if op == 'band':
        return int(vals[0]) & int(vals[1])
    if op == 'bor':
        return int(vals[0]) | int(vals[1])
    if op == 'bxor':
        return int(vals[0]) ^ int(vals[1])
    if op == 'bnot':
        return ~int(vals[0])
    if op == 'min':
        seq = vals[0] if len(vals) == 1 else vals
        return min(seq)
    if op == 'max':
        seq = vals[0] if len(vals) == 1 else vals
        return max(seq)
    if op == 'len':
        return len(vals[0])
    if op == 'cat':
        return tuple(vals[0]) + tuple(vals[1])
    if op == 'zip':
        return tuple(zip(vals[0], vals[1]))
    if op == 'all':
        return all(vals[0])
    if op == 'any':
        return any(vals[0])
    if op == 'is_tuple':
        return isinstance(vals[0], tuple)
    if op == 'dict':
        return dict(vals[0]) if vals else {}
    if op == 'has':
        return vals[1] in vals[0]
    if op == 'lookup':
        return vals[0].get(vals[1], vals[2] if len(vals) > 2 else None)
    if op == 'put':
        nxt = dict(vals[0])
        nxt[vals[1]] = vals[2]
        return nxt
    if op == 'keys':
        return tuple(vals[0].keys())
    raise ValueError(f'Unknown VM primitive operation: {op!r}')


class VM:
    """Metered functional S-expression Virtual Machine."""

    def __init__(self, compiled=True, profile=False, fuel=100_000):
        self.compiled = bool(compiled)
        self.profile = bool(profile)
        self.fuel = None if fuel is None else int(fuel)
        self.steps = 0
        self.counts = {}
        self._compiled_exprs = {}

    def _tick(self):
        charge("vm_steps")
        self.steps += 1
        if self.fuel is not None and self.steps > self.fuel:
            raise FuelExhausted(f'VM fuel exhausted ({self.steps} > {self.fuel})')

    def _compile(self, expr):
        try:
            cached = self._compiled_exprs.get(expr)
        except TypeError:
            cached = None
        if cached is not None:
            return cached

        if not isinstance(expr, tuple) or not expr:
            const_val = expr

            def fn_const(vm, _prog, _env):
                vm._tick()
                return const_val

            fn = fn_const
        else:
            tag = expr[0]
            if tag == 'q':
                lit = expr[1]

                def fn_q(vm, _prog, _env):
                    vm._tick()
                    return lit

                fn = fn_q
            elif tag == 'v':
                vname = expr[1]

                def fn_v(vm, _prog, env):
                    vm._tick()
                    return env[vname]

                fn = fn_v
            elif tag == 'tuple':
                c_items = tuple(self._compile(ch) for ch in expr[1:])

                def fn_tup(vm, prog, env):
                    vm._tick()
                    return tuple(ci(vm, prog, env) for ci in c_items)

                fn = fn_tup
            elif tag == 'get':
                c_seq = self._compile(expr[1])
                c_idx = self._compile(expr[2])

                def fn_get(vm, prog, env):
                    vm._tick()
                    s = c_seq(vm, prog, env)
                    i = c_idx(vm, prog, env)
                    return s[i]

                fn = fn_get
            elif tag == 'let':
                vname = expr[1]
                c_val = self._compile(expr[2])
                c_body = self._compile(expr[3])

                def fn_let(vm, prog, env):
                    vm._tick()
                    val = c_val(vm, prog, env)
                    nxt = dict(env)
                    nxt[vname] = val
                    return c_body(vm, prog, nxt)

                fn = fn_let
            elif tag == 'if':
                c_cond = self._compile(expr[1])
                c_then = self._compile(expr[2])
                c_else = self._compile(expr[3])

                def fn_if(vm, prog, env):
                    vm._tick()
                    if c_cond(vm, prog, env):
                        return c_then(vm, prog, env)
                    return c_else(vm, prog, env)

                fn = fn_if
            elif tag == 'map':
                vname = expr[1]
                c_seq = self._compile(expr[2])
                c_body = self._compile(expr[3])

                def fn_map(vm, prog, env):
                    vm._tick()
                    seq = c_seq(vm, prog, env)
                    out = []
                    for item in seq:
                        nxt = dict(env)
                        nxt[vname] = item
                        out.append(c_body(vm, prog, nxt))
                    return tuple(out)

                fn = fn_map
            elif tag == 'filter':
                vname = expr[1]
                c_seq = self._compile(expr[2])
                c_pred = self._compile(expr[3])

                def fn_filter(vm, prog, env):
                    vm._tick()
                    seq = c_seq(vm, prog, env)
                    out = []
                    for item in seq:
                        nxt = dict(env)
                        nxt[vname] = item
                        if c_pred(vm, prog, nxt):
                            out.append(item)
                    return tuple(out)

                fn = fn_filter
            elif tag == 'fold':
                acc_n, item_n = expr[1], expr[2]
                c_seq = self._compile(expr[3])
                c_init = self._compile(expr[4])
                c_body = self._compile(expr[5])

                def fn_fold(vm, prog, env):
                    vm._tick()
                    seq = c_seq(vm, prog, env)
                    acc = c_init(vm, prog, env)
                    for item in seq:
                        nxt = dict(env)
                        nxt[acc_n] = acc
                        nxt[item_n] = item
                        acc = c_body(vm, prog, nxt)
                    return acc

                fn = fn_fold
            elif tag == 'call':
                fname = expr[1]
                c_args = tuple(self._compile(ch) for ch in expr[2:])

                def fn_call(vm, prog, env):
                    vm._tick()
                    vals = [ca(vm, prog, env) for ca in c_args]
                    if vm.profile:
                        vm.counts[fname] = vm.counts.get(fname, 0) + 1
                    defn = prog[fname]
                    params, body = defn[1], defn[3]
                    c_def_body = vm._compile(body)
                    return c_def_body(vm, prog, dict(zip(params, vals)))

                fn = fn_call
            else:
                op = tag
                c_args = tuple(self._compile(ch) for ch in expr[1:])

                def fn_prim(vm, prog, env):
                    vm._tick()
                    vals = [ca(vm, prog, env) for ca in c_args]
                    return _exec_builtin(op, vals)

                fn = fn_prim

        try:
            self._compiled_exprs[expr] = fn
        except TypeError:
            pass
        return fn

    def _eval_interp(self, program, expr, env):
        self._tick()
        if not isinstance(expr, tuple) or not expr:
            return expr
        tag = expr[0]
        if tag == 'q':
            return expr[1]
        if tag == 'v':
            return env[expr[1]]
        if tag == 'tuple':
            return tuple(self._eval_interp(program, ch, env) for ch in expr[1:])
        if tag == 'get':
            s = self._eval_interp(program, expr[1], env)
            i = self._eval_interp(program, expr[2], env)
            return s[i]
        if tag == 'let':
            val = self._eval_interp(program, expr[2], env)
            nxt = dict(env)
            nxt[expr[1]] = val
            return self._eval_interp(program, expr[3], nxt)
        if tag == 'if':
            if self._eval_interp(program, expr[1], env):
                return self._eval_interp(program, expr[2], env)
            return self._eval_interp(program, expr[3], env)
        if tag == 'map':
            seq = self._eval_interp(program, expr[2], env)
            out = []
            for item in seq:
                nxt = dict(env)
                nxt[expr[1]] = item
                out.append(self._eval_interp(program, expr[3], nxt))
            return tuple(out)
        if tag == 'filter':
            seq = self._eval_interp(program, expr[2], env)
            out = []
            for item in seq:
                nxt = dict(env)
                nxt[expr[1]] = item
                if self._eval_interp(program, expr[3], nxt):
                    out.append(item)
            return tuple(out)
        if tag == 'fold':
            seq = self._eval_interp(program, expr[3], env)
            acc = self._eval_interp(program, expr[4], env)
            for item in seq:
                nxt = dict(env)
                nxt[expr[1]] = acc
                nxt[expr[2]] = item
                acc = self._eval_interp(program, expr[5], nxt)
            return acc
        if tag == 'call':
            fname = expr[1]
            vals = [self._eval_interp(program, ch, env) for ch in expr[2:]]
            if self.profile:
                self.counts[fname] = self.counts.get(fname, 0) + 1
            defn = program[fname]
            params, body = defn[1], defn[3]
            return self._eval_interp(program, body, dict(zip(params, vals)))
        vals = [self._eval_interp(program, ch, env) for ch in expr[1:]]
        return _exec_builtin(tag, vals)

    def eval(self, program, expr, env=None):
        active_env = {} if env is None else dict(env)
        if self.compiled:
            return self._compile(expr)(self, program, active_env)
        return self._eval_interp(program, expr, active_env)

    def call(self, program, fn_name, *args):
        defn = program[fn_name]
        params, body = defn[1], defn[3]
        if len(args) != len(params):
            raise ValueError(f'Arity mismatch calling {fn_name!r}: expected {len(params)}, got {len(args)}')
        if self.profile:
            self.counts[fn_name] = self.counts.get(fn_name, 0) + 1
        return self.eval(program, body, dict(zip(params, args)))
