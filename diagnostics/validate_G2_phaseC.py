#!/usr/bin/env python3
"""One sequential Phase C invocation; fail closed, bind certificate to sources/tests."""
import json,sys,subprocess,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from run_capped_population import G2_PHASE_C_COMMANDS,G2_PHASE_C_CERT,g2_validation_identity,file_sha
from checkpoint_manager import atomic_json
from cli import verify_package_architecture

def main():
    if not __debug__:raise ValueError('assertions required')
    G2_PHASE_C_CERT.unlink(missing_ok=True)
    directory=G2_PHASE_C_CERT.parent/'phaseC';directory.mkdir(parents=True,exist_ok=True)
    before=g2_validation_identity();runs=[]
    for i,cmd in enumerate(G2_PHASE_C_COMMANDS):
        log=directory/f'{i+1:02d}.log';start=time.monotonic()
        print('START',i+1,*cmd,flush=True)
        with log.open('wb') as f: r=subprocess.run([sys.executable,'-B',*cmd],cwd=ROOT,stdout=f,stderr=subprocess.STDOUT)
        entry=dict(command=list(cmd),exit=r.returncode,elapsed_s=round(time.monotonic()-start,3),log=str(log.relative_to(ROOT)),sha256=file_sha(log));runs.append(entry)
        atomic_json(directory/'status.json',dict(runs=runs,status='failed' if r.returncode else 'running'))
        print('END',i+1,r.returncode,entry['elapsed_s'],flush=True)
        if r.returncode:return r.returncode
    dag=verify_package_architecture()
    if before!=g2_validation_identity():raise ValueError('source/test identity changed during Phase C')
    result=dict(status='pass',identity=before,runs=runs,dag=dag)
    atomic_json(G2_PHASE_C_CERT,result);atomic_json(directory/'status.json',dict(runs=runs,status='pass',dag=dag))
    print('PHASE_C_PASS',flush=True);return 0
if __name__=='__main__':sys.exit(main())
