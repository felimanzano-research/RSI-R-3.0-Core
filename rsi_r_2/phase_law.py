"""Exact Sprint 2 amortization accounting for matched episodes.

The active evaluation U includes activation; subtract it before classifying
solver benefit, then subtract it exactly once as maintenance M. Unknown
historical discovery cost D remains None, never silently zero.
"""
from fractions import Fraction


def amortization(episodes, *, discovery_U=None, other_maintenance_U=0):
    episodes = tuple(episodes)
    if not episodes:
        raise ValueError('paired observations required')
    if discovery_U is not None and (type(discovery_U) is not int or discovery_U < 0):
        raise ValueError('invalid discovery cost')
    if type(other_maintenance_U) is not int or other_maintenance_U < 0:
        raise ValueError('invalid maintenance cost')
    ids = [e['id'] for e in episodes]
    if len(set(ids)) != len(ids):
        raise ValueError('duplicate episode')
    diffs = []
    activation = 0
    for e in episodes:
        ref, active, m = (e[k] for k in ('reference_U','active_U','activation_U'))
        if any(type(x) is not int or x < 0 for x in (ref,active,m)) or m > active:
            raise ValueError('invalid paired U values')
        diffs.append(ref - (active-m)); activation += m
    n = len(diffs); pos = [x for x in diffs if x > 0]; neg = [-x for x in diffs if x <= 0]
    rho = Fraction(len(pos), n)
    bc = Fraction(sum(pos),len(pos)) if pos else Fraction(0)
    ac = Fraction(sum(neg),len(neg)) if neg else Fraction(0)
    gross = n * (rho*bc - (1-rho)*ac)
    assert gross == sum(diffs)
    maintenance = activation + other_maintenance_U
    net_without_D = int(gross) - maintenance
    def ratio(x):return dict(numerator=x.numerator, denominator=x.denominator)
    return dict(N=n, beneficial=len(pos), harmful=sum(x<0 for x in diffs), neutral=sum(x==0 for x in diffs),
                rho=ratio(rho), B_c=ratio(bc), A_c=ratio(ac), gross_solver_saving_U=int(gross),
                D_U=discovery_U, M_U=maintenance, activation_U=activation,
                net_before_discovery_U=net_without_D,
                net_U=None if discovery_U is None else net_without_D-discovery_U)
