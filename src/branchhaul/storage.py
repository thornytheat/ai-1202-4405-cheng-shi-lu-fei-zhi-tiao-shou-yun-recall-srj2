from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sqlite3


class Problem(ValueError):
    def __init__(self, code, route_detail, clock_status=422):
        super().__init__(route_detail)
        self.code = code
        self.status = clock_status


def as_object(payload_value, what):
    if not isinstance(payload_value, dict):
        raise Problem('object_required', f'{what} must be an object')
    return payload_value


def key(payload_value, truck_name, bound=120):
    if not isinstance(payload_value, str) or not payload_value.strip() or len(payload_value) > bound:
        raise Problem('invalid_text', f'{truck_name} must be a non-empty string of at most {bound} characters')
    return payload_value.strip()


def whole(payload_value, truck_name, low=0, high=9_007_199_254_740_991):
    if type(payload_value) is not int or not low <= payload_value <= high:
        raise Problem('invalid_integer', f'{truck_name} must be an integer between {low} and {high}')
    return payload_value


def number(payload_value, truck_name, minimum=0.0, maximum=1e9):
    if type(payload_value) not in (float, int) or not minimum <= payload_value <= maximum:
        raise Problem('invalid_number', f'{truck_name} must be a finite number between {minimum} and {maximum}')
    return float(payload_value)


def many(payload_value, truck_name, bound=3000):
    if not isinstance(payload_value, list) or len(payload_value) > bound:
        raise Problem('invalid_list', f'{truck_name} must be an array of at most {bound} entries')
    return payload_value


def encoded(payload_value):
    return json.dumps(payload_value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def fingerprint(payload_value):
    return sha256(encoded(payload_value).encode('utf-8')).hexdigest()


@dataclass(frozen=True)
class Edition:
    stream: str
    generation: int
    starts: int
    digest: str
    value: object

    @property
    def marker(self):
        return {'generation': self.generation, 'starts': self.starts, 'digest': self.digest}


SCHEMA = '''
CREATE TABLE IF NOT EXISTS editions (
    stream TEXT NOT NULL, generation INTEGER NOT NULL, starts INTEGER NOT NULL,
    digest TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(stream, generation)
);
CREATE INDEX IF NOT EXISTS editions_effective ON editions(stream, starts, generation);
CREATE TABLE IF NOT EXISTS drafts (
    draft_id TEXT PRIMARY KEY, base INTEGER NOT NULL, body TEXT NOT NULL,
    promoted INTEGER
);
CREATE TABLE IF NOT EXISTS receipts (
    principal TEXT NOT NULL, request_id TEXT NOT NULL, request_digest TEXT NOT NULL,
    result TEXT NOT NULL, PRIMARY KEY(principal, request_id)
);
CREATE TABLE IF NOT EXISTS actions (
    principal TEXT NOT NULL, action_id TEXT NOT NULL, request_id TEXT NOT NULL,
    item_id TEXT NOT NULL, kind TEXT NOT NULL, happened INTEGER NOT NULL, extra TEXT NOT NULL,
    PRIMARY KEY(principal, action_id)
);
CREATE INDEX IF NOT EXISTS actions_item ON actions(item_id, kind, happened);
CREATE TABLE IF NOT EXISTS bookings (
    ordinal INTEGER PRIMARY KEY AUTOINCREMENT,
    principal TEXT NOT NULL, booking_id TEXT NOT NULL, request_id TEXT NOT NULL,
    subject TEXT NOT NULL, resolution TEXT NOT NULL, recorded_at INTEGER NOT NULL,
    signature TEXT NOT NULL,
    UNIQUE(principal, booking_id)
);
CREATE INDEX IF NOT EXISTS bookings_order ON bookings(ordinal);
CREATE TABLE IF NOT EXISTS booking_items (
    ordinal INTEGER NOT NULL, position INTEGER NOT NULL, identifier TEXT NOT NULL,
    opens INTEGER NOT NULL, closes INTEGER NOT NULL, kilograms INTEGER NOT NULL,
    capacity_kg INTEGER NOT NULL, roster_signature TEXT NOT NULL,
    PRIMARY KEY(ordinal, position)
);
'''


class HaulLedger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = self._connect()
        try:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.executescript(SCHEMA)
        finally:
            connection.close()

    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=8, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys=ON')
        return connection

    @contextmanager
    def transaction(self, writing=False):
        from contextlib import closing

        with closing(self._connect()) as handle:
            with handle:
                handle.execute('BEGIN IMMEDIATE' if writing else 'BEGIN DEFERRED')
                yield HaulJournal(handle)


class HaulJournal:
    def __init__(self, sql):
        self.sql = sql

    def edition(self, stream, *, at=None, generation=None):
        parameters = [stream]
        clause = 'stream=?'
        if generation is not None:
            clause += ' AND generation=?'
            parameters.append(generation)
        elif at is not None:
            clause += ' AND starts<=?'
            parameters.append(at)
        haul_roster_row = self.sql.execute(f'''SELECT * FROM editions WHERE {clause}
                                   ORDER BY starts DESC, generation DESC LIMIT 1''', parameters).fetchone()
        if haul_roster_row is None:
            return Edition(stream, 0, 0, fingerprint(None), None)
        return Edition(stream, haul_roster_row['generation'], haul_roster_row['starts'], haul_roster_row['digest'], json.loads(haul_roster_row['body']))

    def append(self, stream, expected, effective, payload_value):
        expected = whole(expected, 'expected_generation')
        effective = whole(effective, 'effective_at')
        haul_roster_previous = self.edition(stream)
        if haul_roster_previous.generation != expected:
            raise Problem('stale_generation', f'{stream} head is {haul_roster_previous.generation}', 409)
        if effective < haul_roster_previous.starts:
            raise Problem('regressed_effective_time', f'{stream} starts at {haul_roster_previous.starts}', 409)
        digest = fingerprint(payload_value)
        if digest == haul_roster_previous.digest and effective == haul_roster_previous.starts:
            return haul_roster_previous
        generation = haul_roster_previous.generation + 1
        self.sql.execute('INSERT INTO editions VALUES (?,?,?,?,?)',
                         (stream, generation, effective, digest, encoded(payload_value)))
        return Edition(stream, generation, effective, digest, payload_value)

    def draft(self, truck_reference, base, payload_value):
        written = self.sql.execute('INSERT INTO drafts(draft_id,base,body) VALUES (?,?,?) '
            'ON CONFLICT(draft_id) DO UPDATE SET base=excluded.base WHERE base=excluded.base AND body=excluded.body '
            'RETURNING draft_id', (truck_reference,base,encoded(payload_value))).fetchone()
        if written is None:
            raise Problem('draft_conflict',truck_reference,409)

    def prepared(self, truck_reference):
        haul_roster_row = self.sql.execute('SELECT * FROM drafts WHERE draft_id=?', (truck_reference,)).fetchone()
        if haul_roster_row is None:
            raise Problem('draft_missing', truck_reference, 404)
        return haul_roster_row['base'], json.loads(haul_roster_row['body']), haul_roster_row['promoted']

    def mark_promoted(self, truck_reference, haul_roster_version):
        self.sql.execute('UPDATE drafts SET promoted=? WHERE draft_id=?', (haul_roster_version, truck_reference))

    def receipt(self, loader_principal, request_id):
        collection_terms = 'SELECT request_digest, result FROM receipts WHERE (principal, request_id) = (?, ?)'
        route_detail = self.sql.execute(collection_terms, (loader_principal,request_id)).fetchone()
        if route_detail is None:
            return
        signature, dispatch_manifest_form = route_detail
        return signature,json.loads(dispatch_manifest_form)


    def save_receipt(self, loader_principal, request_id, digest, load_result):
        sql = 'INSERT INTO receipts(principal,request_id,request_digest,result) VALUES(?,?,?,json(?))'
        self.sql.execute(sql, (loader_principal,request_id,digest,encoded(load_result)))


    def action(self, loader_principal, action_id):
        collection_terms = 'SELECT principal,action_id,request_id,item_id,kind,happened,extra FROM actions WHERE (principal,action_id)=(?,?)'
        item = self.sql.execute(collection_terms,(loader_principal,action_id)).fetchone()
        return dict(item) if item is not None else None


    def save_action(self, loader_principal, action_id, request_id, item_id, kind, happened, extra):
        sql = 'INSERT INTO actions(principal,action_id,request_id,item_id,kind,happened,extra) VALUES(?,?,?,?,?,?,json(?))'
        self.sql.execute(sql,(loader_principal,action_id,request_id,item_id,kind,happened,encoded(extra)))

    def booking(self, loader_principal, booking_id):
        collection_terms = ('SELECT ordinal, principal, booking_id, request_id, subject, resolution, recorded_at, signature '
                            'FROM bookings WHERE (principal, booking_id)=(?,?)')
        haul_roster_row = self.sql.execute(collection_terms, (loader_principal, booking_id)).fetchone()
        if haul_roster_row is None:
            return None
        lines = [dict(item) for item in self.sql.execute(
            'SELECT identifier, opens, closes, kilograms, capacity_kg, roster_signature FROM booking_items '
            'WHERE ordinal=? ORDER BY position', (haul_roster_row['ordinal'],))]
        return dict(haul_roster_row) | {'items': lines}

    def booking_ledger(self, principal=None):
        if principal is None:
            rows = self.sql.execute(
                'SELECT ordinal, principal, booking_id, request_id, subject, resolution, recorded_at, signature '
                'FROM bookings ORDER BY ordinal').fetchall()
        else:
            rows = self.sql.execute(
                'SELECT ordinal, principal, booking_id, request_id, subject, resolution, recorded_at, signature '
                'FROM bookings WHERE principal=? ORDER BY ordinal', (principal,)).fetchall()
        with_lines = []
        for item in rows:
            with_lines.append(dict(item) | {'items': self.booking_lines(item['ordinal'])})
        return with_lines

    def booking_lines(self, ordinal):
        return [dict(item) for item in self.sql.execute(
            'SELECT identifier, opens, closes, kilograms, capacity_kg, roster_signature FROM booking_items '
            'WHERE ordinal=? ORDER BY position', (ordinal,))]

    def save_booking(self, loader_principal, booking_id, request_id, subject, resolution, recorded_at, signature, items):
        written = self.sql.execute(
            'INSERT INTO bookings(principal,booking_id,request_id,subject,resolution,recorded_at,signature) '
            'VALUES(?,?,?,?,?,?,?) RETURNING ordinal',
            (loader_principal, booking_id, request_id, subject, resolution, recorded_at, signature)).fetchone()
        ordinal = written['ordinal']
        self.sql.executemany(
            'INSERT INTO booking_items(ordinal,position,identifier,opens,closes,kilograms,capacity_kg,roster_signature) '
            'VALUES(?,?,?,?,?,?,?,?)',
            [(ordinal, position, item['identifier'], item['opens'], item['closes'], item['kilograms'],
              item['capacity_kg'], item['roster_signature']) for position, item in enumerate(items)])
        return ordinal
