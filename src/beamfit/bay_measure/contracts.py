from dataclasses import dataclass
import unicodedata


@dataclass(frozen=True)
class Span:
    start: int
    stop: int
    surface: str
    replacement: str
    priority: int


@dataclass(frozen=True)
class SearchTerms:
    edition: int
    stamp: str
    original: str
    changed: str
    positive: tuple[str, ...]
    excluded: tuple[str, ...]
    rewrites: tuple[Span, ...]
    carried: bool
    facts: dict


def normalize_with_offsets(raw):
    boundaries = [0]
    boundaries.extend(point for point, char in enumerate(raw[1:],1) if not unicodedata.category(char).startswith('M'))
    boundaries.append(len(raw))
    parts = [(start,end,unicodedata.normalize('NFKC',raw[start:end]).casefold())
             for start,end in zip(boundaries,boundaries[1:]) if start < end]
    rendered = ''.join(value for _,_,value in parts)
    return rendered,tuple((start,end) for start,end,value in parts for _ in value)


def normalized(raw):
    return normalize_with_offsets(raw)[0]
