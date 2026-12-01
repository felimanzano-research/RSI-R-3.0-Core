#!/usr/bin/env python3
import json,zipfile,hashlib,pathlib
from collections import defaultdict
from verify_escape_dag import graph
root=pathlib.Path(__file__).resolve().parents[1];base=root.parent/'RSI_R_3_0_Core_Sprint2_G2_A_microcierre_COMPLETO.zip'
with zipfile.ZipFile(base) as z:old={n:z.read(n).decode() for n in z.namelist() if n.startswith('rsi_r_2/') and n.endswith('.py') and n.count('/')==1}
new={str(p.relative_to(root)):p.read_text() for p in (root/'rsi_r_2').glob('*.py')}
og,ng=graph(old),graph(new)
assert og==ng and old.keys()==new.keys()
seen=set();visiting=set();adj=defaultdict(set)
for a,b in ng:adj[a].add(b)
def dfs(a):
 if a in visiting:raise ValueError('cycle')
 if a in seen:return
 visiting.add(a)
 for b in sorted(adj[a]):dfs(b)
 visiting.remove(a);seen.add(a)
for a in {pathlib.Path(p).stem for p in new}:dfs(a)
rec=dict(modules=len(new),edges_before=len(og),edges_after=len(ng),added=sorted(ng-og),removed=sorted(og-ng),acyclic=True)
print(rec);(root/'logs/G2_A3/dag.json').write_text(json.dumps(rec,indent=2))
manifest=(root/'SHA256SUMS_G2_A_MICROCLOSE.txt').read_text().splitlines();changed=[];same=0
for line in manifest:
 sha,path=line.split(maxsplit=1);path=path.lstrip('*');now=hashlib.sha256((root/path).read_bytes()).hexdigest()
 if sha==now:same+=1
 else:changed.append(dict(path=path,before=sha,after=now))
assert {c['path'] for c in changed}=={'./rsi_r_2/contextual_memory.py','./rsi_r_2/productivity_assay.py','./rsi_r_2/tasks.py'}
rec=dict(base_zip_sha256=hashlib.sha256(base.read_bytes()).hexdigest(),manifest_entries=len(manifest),identical=same,changed=changed)
(root/'logs/G2_A3/integrity.json').write_text(json.dumps(rec,indent=2));print(rec)
