"""Bounded stratified frontier; priority within each stratum remains the scheduler's."""
import heapq


def operator_count(term):
    if not isinstance(term, tuple) or not term or term[0] in ('v', 'q', '__typed_hole__'):
        return 0
    if term[0] in ('call', 'partial'):
        return int(term[1] != 'policy_bundle') + sum(operator_count(c) for c in term[2:])
    return sum(operator_count(c) for c in term[1:])


class StratifiedFrontier:
    """Four heaps per safety tier. A hard atomic quota reserves output for compositions.

    Weighted rotation counts pops, not expansions; empty/saturated strata are skipped.
    Both tiers share output quotas and the rotation cursor. No entries are discarded.
    """
    schedule = (0, 1, 2, 1, 3, 0, 1, 2, 1, 2)

    def __init__(self, limit, *, balanced=False):
        self.limit = limit
        self.balanced = balanced
        self.prefer_closed = [True]*4
        self.caps = (limit // 3, limit - limit // 3)
        self.returned = [0, 0, 0, 0]
        self.pops = [0, 0, 0, 0]
        self.expanded = [0, 0, 0, 0]
        self.cursor = 0
        self.heaps = [[[], [], [], []] for _ in range(2)]
        self.closed_heaps = [[[], [], [], []] for _ in range(2)]

    @staticmethod
    def stratum(term):
        return min(3, operator_count(term))

    @staticmethod
    def partial(term):
        if not isinstance(term, tuple) or not term:
            return False
        if term[0] == '__typed_hole__':
            return True
        if term[0] in ('v', 'q'):
            return False
        return any(StratifiedFrontier.partial(c) for c in term[1:])

    def push(self, tier, entry):
        s = self.stratum(entry[4])
        queues = (self.closed_heaps if self.balanced and s > 0 and not self.partial(entry[4]) else self.heaps)
        heapq.heappush(queues[tier][s], entry)

    def eligible(self, s):
        return (self.returned[0] < self.caps[0] if s == 0 else
                sum(self.returned[1:]) < self.caps[1])

    def pop(self):
        for tier in (0, 1):
            for offset in range(len(self.schedule)):
                idx = (self.cursor + offset) % len(self.schedule)
                s = self.schedule[idx]
                partials, closed = self.heaps[tier][s], self.closed_heaps[tier][s]
                if (partials or closed) and self.eligible(s):
                    self.cursor = (idx + 1) % len(self.schedule)
                    self.pops[s] += 1
                    if closed and (not partials or self.prefer_closed[s]):
                        self.prefer_closed[s] = False
                        return heapq.heappop(closed)
                    self.prefer_closed[s] = True
                    return heapq.heappop(partials)
        return None

    def entries(self, tier):
        return [entry for heaps in (self.heaps, self.closed_heaps) for heap in heaps[tier] for entry in heap]

    def size(self, tier):
        return sum(len(h) for heaps in (self.heaps, self.closed_heaps) for h in heaps[tier])

    def record(self):
        return dict(schema='rsi_r_2.2.stratified.v1', caps=list(self.caps),
                    schedule=list(self.schedule), returned=self.returned[:],
                    pops=self.pops[:], expanded=self.expanded[:],
                    remaining=[[len(self.heaps[t][s])+len(self.closed_heaps[t][s]) for s in range(4)] for t in range(2)],
                    **({"balanced": True, "closed_remaining": [[len(h) for h in tier] for tier in self.closed_heaps]} if self.balanced else {}))


class SlotFrontier(StratifiedFrontier):
    """Diversity by syntactic edit slot, complexity and closure; unchanged safety tiers.
    Slot 6 represents joint/unknown edits. Atomic/compound caps unchanged.
    """
    def __init__(self, limit, incumbent):
        super().__init__(limit, balanced=True)
        self.incumbent = incumbent
        self.buckets = [[[[[], []] for _ in range(7)] for _ in range(4)] for _ in range(2)]
        self.slot_pops = [[0]*7 for _ in range(4)]
        self.slot_returns = [[0]*7 for _ in range(4)]
        self.slot_prefer_closed = [[True]*7 for _ in range(4)]

    def slot(self, term):
        if not isinstance(term, tuple) or len(term) != 8 or term[:2] != ('call', 'policy_bundle'):
            return 6
        diff = [i for i,(a,b) in enumerate(zip(term[2:], self.incumbent[2:])) if a != b]
        return diff[0] if len(diff) == 1 else 6

    def push(self, tier, entry):
        term = entry[4]
        s, j = self.stratum(term), self.slot(term)
        heapq.heappush(self.buckets[tier][s][j][int(not self.partial(term))], entry)

    def pop(self):
        for tier in (0, 1):
            for offset in range(len(self.schedule)):
                idx = (self.cursor + offset) % len(self.schedule)
                s = self.schedule[idx]
                if not self.eligible(s):
                    continue
                available = [j for j,(p,c) in enumerate(self.buckets[tier][s]) if p or c]
                if not available:
                    continue
                j = min(available, key=lambda x:(self.slot_returns[s][x],self.slot_pops[s][x],x))
                p,c = self.buckets[tier][s][j]
                self.cursor = (idx + 1) % len(self.schedule)
                self.pops[s] += 1
                self.slot_pops[s][j] += 1
                if c and (not p or self.slot_prefer_closed[s][j]):
                    self.slot_prefer_closed[s][j] = False
                    return heapq.heappop(c)
                self.slot_prefer_closed[s][j] = True
                return heapq.heappop(p)
        return None

    def note_return(self, term):
        s = self.stratum(term)
        self.returned[s] += 1
        self.slot_returns[s][self.slot(term)] += 1

    def entries(self, tier):
        return [e for strata in self.buckets[tier] for pair in strata for h in pair for e in h]

    def size(self, tier):
        return sum(len(h) for strata in self.buckets[tier] for pair in strata for h in pair)

    def record(self):
        return dict(schema='rsi_r_2.2.slot_frontier.v1', caps=list(self.caps), schedule=list(self.schedule),
                    returned=self.returned[:], pops=self.pops[:], expanded=self.expanded[:], balanced=True,
                    remaining=[[sum(len(h) for pair in strata for h in pair) for strata in tier] for tier in self.buckets],
                    closed_remaining=[[sum(len(pair[1]) for pair in strata) for strata in tier] for tier in self.buckets],
                    slot_pops=self.slot_pops, slot_returns=self.slot_returns)


class DiverseFrontier(SlotFrontier):
    """Experimental output quotas and root-operator diversity. Quotas are ceilings,
    not a guarantee of existence: a search may finish short of its limit.
    A deferred pop is reserved every fourth successful pop when eligible.
    """
    def __init__(self, limit, incumbent, *, quotas, operators):
        super().__init__(limit, incumbent)
        self.quotas, self.operators = quotas, operators
        self.cells = {}
        self.cell_pops = {}
        self.op_returns = {}
        self.group_returns = [0]*4
        # object atomic/compound, meta atomic/compound. Joint belongs to object.
        self.group_caps = [limit//6, limit//3, limit//6, limit-limit//6*2-limit//3]
        self.tier_pops = [0,0]

    def edit(self, term):
        j = self.slot(term)
        if j == 6:
            changed = [b for a,b in zip(self.incumbent[2:], term[2:]) if a != b] if isinstance(term,tuple) and term[:2]==('call','policy_bundle') else []
        else:
            changed = [term[j+2]]
        ops = sum(operator_count(x) for x in changed)
        op = next((str(x[1]) for x in changed if isinstance(x,tuple) and x[0] in ('call','partial')), 'atomic_or_hole')
        is_meta = j in (3,4,5)
        if j==6 and isinstance(term,tuple) and term[:2]==('call','policy_bundle'):
            inds=[i for i,(a,b) in enumerate(zip(self.incumbent[2:],term[2:])) if a!=b]
            is_meta=bool(inds) and all(i>=3 for i in inds)
        return j, min(3,ops), op if self.operators else '*', 2*int(is_meta)+int(ops>0)

    def push(self,tier,entry):
        j,s,op,g=self.edit(entry[4])
        k=(tier,s,j,op,g,int(not self.partial(entry[4])))
        heapq.heappush(self.cells.setdefault(k,[]),entry)

    def eligible_cell(self,k):
        t,s,j,op,g,c=k
        if self.quotas:
            # reserve each order/complexity group; limit single-slot dominance
            return self.group_returns[g]<self.group_caps[g] and sum(x[j] for x in self.slot_returns)<max(1,self.limit//6 if j!=6 else self.limit//12)
        return self.eligible(s)

    def pop(self):
        eligible=[k for k,h in self.cells.items() if h and self.eligible_cell(k)]
        if not eligible:return None
        tiers={k[0] for k in eligible}
        want=1 if self.quotas and (sum(self.tier_pops)+1)%4==0 else 0
        tier=want if want in tiers else min(tiers)
        eligible=[k for k in eligible if k[0]==tier]
        # Preserve alternating atomic/compound and slot fairness, select least used root family.
        for offset in range(len(self.schedule)):
            idx=(self.cursor+offset)%len(self.schedule); s=self.schedule[idx]
            ks=[k for k in eligible if k[1]==s]
            if not ks:continue
            def key(k):
                _,_,j,op,g,c=k
                grp=(self.group_returns[g]/max(1,self.group_caps[g])) if self.quotas else 0
                return (grp,self.slot_returns[s][j],self.slot_pops[s][j],
                        self.op_returns.get((s,j,op),0),
                        c!=int(self.slot_prefer_closed[s][j]),self.cell_pops.get(k,0),self.cells[k][0][:4],k)
            k=min(ks,key=key);_,_,j,op,g,c=k
            self.cursor=(idx+1)%len(self.schedule); self.pops[s]+=1; self.slot_pops[s][j]+=1
            self.slot_prefer_closed[s][j]=not bool(c); self.cell_pops[k]=self.cell_pops.get(k,0)+1; self.tier_pops[tier]+=1
            return heapq.heappop(self.cells[k])
        return None

    def stratum(self,term):
        return self.edit(term)[1]

    def note_return(self,term):
        j,s,op,g=self.edit(term)
        self.returned[s]+=1; self.slot_returns[s][j]+=1; self.group_returns[g]+=1
        k=(s,j,op);self.op_returns[k]=self.op_returns.get(k,0)+1

    def entries(self,tier):
        return [e for k,h in self.cells.items() if k[0]==tier for e in h]

    def size(self,tier):
        return sum(len(h) for k,h in self.cells.items() if k[0]==tier)

    def record(self):
        return dict(schema='rsi_r_2.2.e1_frontier.v1',quotas=self.quotas,operators=self.operators,
                    caps=list(self.caps),group_caps=self.group_caps,group_returns=self.group_returns,
                    schedule=list(self.schedule),returned=self.returned,pops=self.pops,expanded=self.expanded,
                    slot_pops=self.slot_pops,slot_returns=self.slot_returns,tier_pops=self.tier_pops,
                    operator_returns=[[*k,v] for k,v in sorted(self.op_returns.items())],
                    remaining=[[sum(len(h) for k,h in self.cells.items() if k[0]==t and k[1]==s) for s in range(4)] for t in range(2)])
