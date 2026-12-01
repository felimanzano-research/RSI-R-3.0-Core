#!/usr/bin/env python3
"""Compare all internal source import edges against the frozen F_bridge ZIP."""
import ast,json,sys,zipfile,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
BASE_SHA='b790c71a04126eb752d1b791081a2061542d1353e971b89df639f8eb4579eeb1'

def graph(sources):
    modules={Path(p).stem for p in sources};out=set()
    for path,source in sources.items():
        name=Path(path).stem
        for node in ast.walk(ast.parse(source,filename=path)):
            if isinstance(node,ast.Import):targets=[a.name.split('.')[0] for a in node.names]
            elif isinstance(node,ast.ImportFrom):targets=[(node.module or '').split('.')[0]]
            else:continue
            for dest in targets:
                if dest in modules and dest!=name:out.add((name,dest))
    return out

def main():
    p=Path(sys.argv[1]) if len(sys.argv)>1 else ROOT.parent/'RSI_R_3_0_Core_Sprint1_F_bridge_COMPLETO.zip'
    assert hashlib.sha256(p.read_bytes()).hexdigest()==BASE_SHA
    with zipfile.ZipFile(p) as z:
        old={n:z.read(n).decode() for n in z.namelist() if n.startswith('rsi_r_2/') and n.endswith('.py') and n.count('/')==1}
    new={str(p.relative_to(ROOT)):p.read_text() for p in (ROOT/'rsi_r_2').glob('*.py')}
    og,ng=graph(old),graph(new)
    record=dict(base_sha256=BASE_SHA,modules_old=len(old),modules_new=len(new),edges_old=len(og),edges_new=len(ng),added=sorted(ng-og),removed=sorted(og-ng),unchanged=set(old)==set(new) and og==ng)
    print(json.dumps(record,indent=2));assert record['unchanged']
if __name__=='__main__':main()
