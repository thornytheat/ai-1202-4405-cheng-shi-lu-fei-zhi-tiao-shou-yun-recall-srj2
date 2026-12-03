from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from urllib.parse import parse_qs, urlsplit

from .storage import Problem, encoded


ROOT_ROUTE = '/api/haul'
MAX_BODY = 1_000_000
LOG = logging.getLogger(__name__)


class Service(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, desk, operator=None, readers=None):
        self.desk = desk
        self.operator = operator
        self.readers = readers or {}
        super().__init__(address, JSONHandler)

    def principal(self, authorization, operator=False):
        if authorization is None:
            if operator:
                raise Problem('unauthenticated','operator credential required',401)
            return 'reader'
        words = authorization.split(' ',1)
        if len(words) != 2 or words[0].lower() != 'bearer' or not words[1] or not words[1].isascii():
            raise Problem('unauthenticated','use bearer authorization',401)
        candidate = words[1].encode('ascii')
        authorized = [('operator',self.operator)] if operator else list(self.readers.items())
        matches = [name for name, secret in authorized if secret and compare_digest(secret.encode(),candidate)]
        if not matches:
            family = 'operator_required' if operator else 'unauthenticated'
            raise Problem(family,'key does not grant this operation',403 if operator else 401)
        return matches[0]

    def routes(self):
        base = ['GET /healthz', 'GET /routes', f'POST {ROOT_ROUTE}', f'GET {ROOT_ROUTE}/receipt?request_id=…',
                f'POST {ROOT_ROUTE}/feedback', f'POST {ROOT_ROUTE}/booking',
                f'GET {ROOT_ROUTE}/booking?booking_id=…', 'GET /api/admin/editions']
        return base + [f'POST /api/admin/{name}' for name in self.desk.commands]


class JSONHandler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(12)

    def log_message(self, format, *args):
        if len(args) >= 2:
            LOG.info('HTTP %s %s', self.command, args[1])

    def send_json(self, status, response):
        body = encoded(response).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','private, no-store')
        self.end_headers()
        self.wfile.write(body)

    def payload(self):
        import re

        mime = self.headers.get('Content-Type','').split(';',1)[0].lower().strip()
        if mime != 'application/json':
            raise Problem('invalid_content_type','submit an application/json document',415)
        size = self.headers.get('Content-Length','')
        if re.fullmatch(r'[0-9]{1,12}',size) is None:
            raise Problem('length_required','content length missing or malformed',411)
        limit = int(size)
        if not 1 <= limit <= MAX_BODY:
            raise Problem('oversize_body','request body exceeds accepted size',413)
        parser = json.JSONDecoder(parse_constant=reject_number)
        try:
            data = self.rfile.read(limit)
            if len(data) < limit:
                raise ValueError('partial content')
            return parser.decode(data.decode('utf-8'))
        except (ValueError,UnicodeError,RecursionError):
            raise Problem('invalid_json','could not decode document',400) from None

    def dispatch(self):
        parts = urlsplit(self.path)
        authorization = self.headers.get('Authorization')
        dashboard = self.server
        workspace = dashboard.desk
        path = tuple(parts.path[1:].split('/'))
        if path[:2] == ('api','admin') and len(path) == 3:
            dashboard.principal(authorization,operator=True)
            return self.manage_endpoint(path[-1],workspace)
        if self.command == 'GET':
            if path == ('routes',):
                return {'routes':dashboard.routes()}
            if path == ('healthz',):
                return dict(engine='sqlite-wal',status='ok',service='branchhaul')
            if path == ('api','haul','receipt'):
                origin = dashboard.principal(authorization)
                parameters = parse_qs(parts.query,keep_blank_values=True,max_num_fields=8)
                references = parameters.get('request_id', [])
                if len(references) != 1:
                    raise Problem('invalid_request_id','missing or repeated receipt identifier',400)
                return workspace.receipt(origin,references[0])
            if path == ('api','haul','booking'):
                origin = dashboard.principal(authorization)
                parameters = parse_qs(parts.query,keep_blank_values=True,max_num_fields=8)
                references = parameters.get('booking_id', [])
                if len(references) != 1:
                    raise Problem('invalid_booking_id','missing or repeated booking identifier',400)
                moments = parameters.get('at', [])
                if moments and len(moments) != 1:
                    raise Problem('invalid_at','at most one readback moment is accepted',400)
                at = None
                if moments:
                    if not moments[0].isdigit():
                        raise Problem('invalid_at','readback moment must be a UTC Unix second')
                    at = int(moments[0])
                return workspace.booking_readback(origin, references[0], at)
        elif path in (('api','haul'),('api','haul','feedback'),('api','haul','booking')):
            origin = dashboard.principal(authorization)
            issued = self.payload()
            if path[-1]=='feedback':
                return workspace.feedback(origin,issued)
            if path[-1]=='booking':
                return workspace.booking(origin,issued)
            return workspace.search(issued,origin)
        raise Problem('route_missing','route not registered',404)


    def manage_endpoint(self, action, desk):
        if action == 'editions' and self.command=='GET':
            return desk.editions()
        if self.command=='POST' and action in desk.commands:
            return desk.manage(action,self.payload())
        raise Problem('route_missing','operator action not registered',404)

    def respond(self):
        try:
            result = self.dispatch()
        except (ValueError, TimeoutError) as rejection:
            if isinstance(rejection,Problem):
                reply = (rejection.status,{'error':rejection.code,'detail':str(rejection)})
            else:
                reply = (400,{'error':'bad_request'})
        else:
            reply = (200,result)
        try:
            self.send_json(*reply)
        except ConnectionError:
            return

    do_GET = respond
    do_POST = respond


def reject_number(value):
    raise ValueError(f'{value} is not a JSON number')


def credentials():
    operator = os.getenv('SEARCH_OPERATOR_KEY') or None
    tokens = json.loads(os.getenv('SEARCH_READER_KEYS') or '{}')
    if not isinstance(tokens, dict) or any(not isinstance(key, str) or not key.isascii() or not key
                                           for key in tokens.values()):
        raise ValueError('SEARCH_READER_KEYS must map principal names to ASCII keys')
    if operator and not operator.isascii():
        raise ValueError('SEARCH_OPERATOR_KEY must be ASCII')
    if len(set(tokens.values())) != len(tokens) or (operator is not None and operator in tokens.values()):
        raise ValueError('reader and operator keys must be distinct')
    if 'reader' in tokens:
        raise ValueError('reader is reserved for anonymous public access')
    return operator, tokens
