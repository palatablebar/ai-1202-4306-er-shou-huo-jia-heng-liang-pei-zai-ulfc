from dataclasses import dataclass
from hashlib import sha256
import json
import math
import re
from time import time


class Problem(ValueError):
    def __init__(self, code, field=None, status=400):
        self.code = code
        self.field = field
        self.status = status
        super().__init__(code if field is None else f'{code}: {field}')

    def response(self):
        result = {'error': self.code}
        if self.field is not None:
            result['field'] = self.field
        return result


def fail(code, field):
    raise Problem(code, field)


def record(value, field):
    if isinstance(value,dict):
        return value
    fail('OBJECT_REQUIRED',field)


def vector(value, field, limit=256):
    if isinstance(value,list) and len(value)<=limit:
        return value
    fail('LIST_REQUIRED_OR_TOO_LARGE',field)


def text(value, field, limit=160, *, blank=False):
    if not isinstance(value,str) or len(value)>limit:
        fail('TEXT_REQUIRED_OR_TOO_LONG',field)
    normalized = value.strip()
    if not blank and not normalized:
        fail('INVALID_TEXT',field)
    if any(ch=='\x00' or '\ud800'<=ch<='\udfff' for ch in normalized):
        fail('INVALID_TEXT',field)
    return normalized


def key(value, field):
    data = text(value,field,96)
    if re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.:/-]*',data):
        return data
    fail('INVALID_IDENTIFIER',field)


def integer(value, field, minimum=0, maximum=4_102_444_800):
    if value.__class__ is int and minimum<=value<=maximum:
        return value
    fail('INTEGER_OUT_OF_RANGE',field)


def real(value, field, minimum=-1e9, maximum=1e9):
    if value.__class__ in (int,float) and minimum<=value<=maximum:
        return float(value)
    fail('NUMBER_OUT_OF_RANGE',field)


def words(value, field, cap=20):
    converted = (text(term,field,80) for term in vector(value,field,cap))
    return tuple(dict.fromkeys(converted))


def moment(value=None):
    return int(time()) if value is None else integer(value,'at')


def stable(document):
    return json.dumps(document,allow_nan=False,ensure_ascii=False,separators=(',',':'),sort_keys=True)


def fingerprint(document):
    return sha256(stable(document).encode('utf-8')).hexdigest()


def pairs(entries):
    converted = dict(entries)
    if len(converted)!=len(entries):
        counts = set()
        for key,_ in entries:
            if key in counts:
                fail('DUPLICATE_JSON_KEY',key)
            counts.add(key)
    return converted


def checked_float(field):
    converted = float(field)
    return converted if math.isfinite(converted) else fail('NON_FINITE_JSON_NUMBER',field)


def decode(payload):
    try:
        decoder = json.JSONDecoder(object_pairs_hook=pairs,parse_float=checked_float,
                                   parse_constant=lambda token:fail('NON_FINITE_JSON_NUMBER',token))
        raw = payload.decode('utf-8') if isinstance(payload,bytes) else payload
        restored = decoder.decode(raw)
        stable(restored).encode('utf-8')
        return restored
    except Problem:
        raise
    except (ValueError,UnicodeError,RecursionError):
        raise Problem('INVALID_JSON') from None


@dataclass(frozen=True)
class Principal:
    name: str
    role: str
    market: str

    def permits(self, audience):
        return self.role == 'operator' or self.role in audience or 'all' in audience


@dataclass(frozen=True)
class RequestFrame:
    actor: Principal
    question: str
    request: str
    at: int
    size: int
    facts: dict
    follows: str | None

    @classmethod
    def read(cls, message, actor):
        prior = message.get('follows')
        facts = record(message.get('facts', {}), 'facts')
        if len(facts) > 32:
            raise Problem('TOO_MANY_FACTS')
        return cls(
            actor,
            text(message.get('query'), 'query', 280, blank=prior is not None),
            key(message.get('request'), 'request'),
            moment(message.get('at')),
            integer(message.get('limit', 5), 'limit', 1, 20),
            facts,
            key(prior, 'follows') if prior is not None else None,
        )
