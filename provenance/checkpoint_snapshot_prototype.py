"""Intergenerational persistence, deliberately outside the cognitive meter.
Linux/POSIX local filesystem; trusted experiment directory (not authentication).
"""
import contextlib
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time

SCHEMA = 'RSI-R-2.2-F-generation-checkpoint-v1'
ROOT = Path(__file__).resolve().parent


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    # Normalize numeric dictionary keys and tuples exactly as the original runner.
    return hashlib.sha256(canonical(json.loads(json.dumps(value, allow_nan=False)))).hexdigest()


def source_identity():
    paths = sorted([* (ROOT/'rsi_r_2').glob('*.py'), ROOT/'run_capped_population.py',
                    ROOT/'checkpoint_manager.py', ROOT/'U_ABSTRACT_MANIFEST.json',
                    ROOT/'results/calibration_v4/calibration.json'])
    return {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def identity(cfg, gen_limit, cam_limit, version, weights):
    return dict(config=cfg.record(), generation_u_limit=gen_limit, campaign_u_limit=cam_limit,
                meter_version=version, weights=list(weights), sources=source_identity(),
                python_implementation=sys.implementation.name,
                python_version=list(sys.version_info[:3]))


def sync_directory(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_json(path, value, *, compressed=False):
    """Publish only after data fsync; a killed writer leaves prior commit intact."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.'+path.name+'.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as raw:
            if compressed:
                with gzip.GzipFile(fileobj=raw, mode='wb', compresslevel=3, mtime=0) as f:
                    f.write(json.dumps(value, separators=(',', ':'), allow_nan=False).encode())
            else:
                raw.write(json.dumps(value, indent=2, allow_nan=False).encode())
            raw.flush()
            os.fsync(raw.fileno())
        os.replace(name, path)
        sync_directory(path.parent)
    finally:
        if os.path.exists(name):
            os.unlink(name)


@contextlib.contextmanager
def campaign_lock(directory):
    """Single writer per arm/seed; OS releases lock even after SIGKILL."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with (directory/'.checkpoint.lock').open('a+b') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            # Clean only our own orphan temporary files, never committed data.
            for pattern in ('.checkpoint.json.gz.*.tmp', '.campaign.json.gz.*.tmp', '.summary.json.*.tmp'):
                for p in directory.glob(pattern):
                    p.unlink()
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


class CheckpointManager:
    def __init__(self, path, expected_identity):
        self.path = Path(path)
        self.identity = expected_identity
        self.io_cpu_ns = 0

    def load(self):
        if not self.path.exists():
            return None
        t = time.process_time_ns()
        with gzip.open(self.path, 'rt') as f:
            envelope = json.load(f)
        if envelope.get('schema') != SCHEMA:
            raise ValueError('unsupported checkpoint schema')
        if envelope.get('identity') != self.identity:
            raise ValueError('checkpoint identity mismatch: config, budget, sources or Python version')
        checksum = envelope.pop('sha256', None)
        if checksum != digest(envelope):
            raise ValueError('checkpoint integrity failure')
        prefix = envelope['prefix']
        if envelope['next_generation'] != len(prefix['transitions']) or not prefix['transitions']:
            raise ValueError('invalid checkpoint boundary')
        self.io_cpu_ns += time.process_time_ns() - t
        return prefix

    def save(self, prefix):
        t = time.process_time_ns()
        envelope = dict(schema=SCHEMA, identity=self.identity,
                        next_generation=len(prefix['transitions']), prefix=prefix)
        envelope['sha256'] = digest(envelope)
        atomic_json(self.path, envelope, compressed=True)
        self.io_cpu_ns += time.process_time_ns() - t

    def remove(self):
        if self.path.exists():
            self.path.unlink()
            sync_directory(self.path.parent)
