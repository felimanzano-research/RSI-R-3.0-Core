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
import sqlite3
import tempfile
import time

SCHEMA = 'RSI-R-2.2-F-generation-journal-v1'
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
    result=dict(config=cfg.record(), generation_u_limit=gen_limit, campaign_u_limit=cam_limit,
                meter_version=version, weights=list(weights), sources=source_identity(),
                python_implementation=sys.implementation.name,
                python_version=list(sys.version_info[:3]))
    if cfg.second_order_mode!='legacy' or cfg.freeze_meta or cfg.meta_stitch_mode!='off':
        result['g2_identity']={k:getattr(cfg,k) for k in ('second_order_mode','freeze_meta','meta_stitch_mode','preserve_policy_occurrences','meta_mutation_depth')}
    return result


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
            for pattern in ('.campaign.json.gz.*.tmp', '.summary.json.*.tmp'):
                for p in directory.glob(pattern):
                    p.unlink()
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _encode(value):
    return gzip.compress(json.dumps(value, separators=(',', ':'), allow_nan=False).encode(), compresslevel=3, mtime=0)


def _decode(blob):
    return json.loads(gzip.decompress(blob))


def _chain(previous, generation, blob):
    return hashlib.sha256(bytes.fromhex(previous) + generation.to_bytes(8, 'big') + blob).hexdigest()


class CheckpointManager:
    """Append-only generation journal, single SQLite database with rollback journal.

    Each transaction adds one completed generation (or an explicitly imported
    validation prefix). No active evaluator or executable pickle is persisted.
    Caller must hold campaign_lock in production.
    """
    def __init__(self, path, expected_identity):
        self.path = Path(path)
        self.identity = expected_identity
        self.io_cpu_ns = 0

    @contextlib.contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=0)
        try:
            connection.execute('PRAGMA journal_mode=DELETE')
            connection.execute('PRAGMA synchronous=FULL')
            yield connection
        finally:
            connection.close()

    def _header(self, db):
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not tables:
            return None
        if tables != {'header', 'generations'}:
            raise ValueError('invalid checkpoint tables')
        records = db.execute('SELECT payload, checksum FROM header').fetchall()
        if len(records) != 1:
            raise ValueError('invalid checkpoint header')
        blob, checksum = records[0]
        if hashlib.sha256(blob).hexdigest() != checksum:
            raise ValueError('checkpoint header integrity failure')
        header = _decode(blob)
        if header.get('schema') != SCHEMA:
            raise ValueError('unsupported checkpoint schema')
        if header.get('identity') != self.identity:
            raise ValueError('checkpoint identity mismatch: config, budget, sources or Python version')
        return header, checksum

    def _check_escape_state(self, state):
        active=self.identity['config'].get('escape_mode','off')!='off'
        if 'escape_mode' in state or ('escape_tried_sigs' in state)!=active:
            raise ValueError('checkpoint escape state/config mismatch')
        if active:
            sigs=state['escape_tried_sigs']
            if not isinstance(sigs,list) or any(not isinstance(x,str) for x in sigs) or len(sigs)!=len(set(sigs)):
                raise ValueError('invalid escape rotation state')

    def load(self):
        if not self.path.exists():
            return None
        t = time.process_time_ns()
        try:
            with self._connect() as db:
                db.execute('BEGIN')
                head = self._header(db)
                if head is None:  # no first transaction committed
                    return None
                header, previous = head
                prefix = header['initial']
                self._check_escape_state(prefix['initial_state'])
                rows = []; cpu = 0
                for g, blob, checksum in db.execute('SELECT generation,payload,checksum FROM generations ORDER BY generation'):
                    if g != len(rows) or _chain(previous, g, blob) != checksum:
                        raise ValueError('checkpoint generation chain integrity failure')
                    value = _decode(blob); row = value['row']; cpu = value['cpu_ns']
                    if row['generation'] != g or type(cpu) is not int or cpu < 0:
                        raise ValueError('invalid checkpoint generation boundary')
                    self._check_escape_state(row['state'])
                    rows.append(row); previous = checksum
                if not rows:
                    raise ValueError('header without committed generation')
                prefix.update(transitions=rows, cpu_ns=cpu, learning_U=rows[-1]['campaign_spent'],
                              hard_commit_failures=sum(r['status']=='commit_failure' for r in rows))
                return prefix
        finally:
            self.io_cpu_ns += time.process_time_ns() - t

    def save(self, prefix):
        t = time.process_time_ns()
        rows = prefix['transitions']
        if not rows:
            raise ValueError('cannot commit empty checkpoint')
        initial = {k:v for k,v in prefix.items() if k not in ('transitions','cpu_ns','learning_U','hard_commit_failures','semantic_digest')}
        self._check_escape_state(initial['initial_state'])
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self._connect() as db, db:
                db.execute('BEGIN IMMEDIATE')
                head = self._header(db)
                if head is None:
                    db.execute('CREATE TABLE header (payload BLOB NOT NULL, checksum TEXT NOT NULL)')
                    db.execute('CREATE TABLE generations (generation INTEGER PRIMARY KEY, payload BLOB NOT NULL, checksum TEXT NOT NULL)')
                    blob = _encode(dict(schema=SCHEMA, identity=self.identity, initial=initial))
                    previous = hashlib.sha256(blob).hexdigest()
                    db.execute('INSERT INTO header VALUES (?,?)',(blob,previous)); start = 0
                else:
                    header, previous = head
                    if digest(header['initial']) != digest(initial):
                        raise ValueError('checkpoint initial state mismatch')
                    last = db.execute('SELECT generation,checksum FROM generations ORDER BY generation DESC LIMIT 1').fetchone()
                    if last is None:
                        raise ValueError('header without committed generation')
                    start, previous = last[0]+1,last[1]
                if start >= len(rows):
                    raise ValueError('checkpoint commit must advance')
                for g in range(start,len(rows)):
                    if rows[g]['generation'] != g:
                        raise ValueError('invalid checkpoint index')
                    self._check_escape_state(rows[g]['state'])
                    cpu = prefix['cpu_ns'] if g==len(rows)-1 else sum(r['cpu_ns'] for r in rows[:g+1])
                    blob = _encode(dict(row=rows[g],cpu_ns=cpu)); checksum = _chain(previous,g,blob)
                    db.execute('INSERT INTO generations VALUES (?,?,?)',(g,blob,checksum))
                    previous = checksum
            sync_directory(self.path.parent)
        finally:
            self.io_cpu_ns += time.process_time_ns() - t

    def remove(self):
        if self.path.exists():
            # SQLite closes and cleans a hot rollback journal before deletion.
            with self._connect() as db:
                db.execute('SELECT name FROM sqlite_master').fetchall()
            self.path.unlink()
            sync_directory(self.path.parent)
