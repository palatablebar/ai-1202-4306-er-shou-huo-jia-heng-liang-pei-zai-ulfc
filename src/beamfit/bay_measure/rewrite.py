import unicodedata
from ..primitives import integer, key, real
from string import ascii_lowercase, digits
import re

from .contracts import Span, normalize_with_offsets, normalized
from ..primitives import Problem


WORDS = re.compile(r'[\u3400-\u9fff]+|[a-z0-9]+(?:[.:-][a-z0-9]+)*|[^\W_\u3400-\u9fff]+', re.UNICODE)
FILLERS = frozenset({'找', '查', '问', '看', '借', '办', '调', '配', '约', '还有呢', '同前', '呢', 'where', 'please'})


def tokens(value):
    return tuple(dict.fromkeys(word.group(0) for word in WORDS.finditer(normalized(value))
                               if word.group(0) not in FILLERS))


def literal_matches(phrase, aliases, locale, at):
    words = {(normalized(item['term']), normalized(item['target']), item['priority']*2 + (locale!='any' and locale==item['locale']))
             for item in aliases if item['locale'] in (locale,'any') and item['from'] <= at < item['until']}
    for lookup, expansion, rank in sorted(words):
        if not lookup:
            continue
        begins = 0
        while (start := phrase.find(lookup,begins)) >= 0:
            finish = start+len(lookup)
            begins = start+1
            if start > 0 and lookup[0] in ascii_lowercase+digits and phrase[start-1] in ascii_lowercase+digits:
                continue
            if finish<len(phrase) and lookup[-1] in ascii_lowercase+digits and phrase[finish] in ascii_lowercase+digits:
                continue
            yield start,finish,expansion,rank


def select_matches(options):
    from collections import defaultdict
    by_channel = defaultdict(list)
    for entry in options:
        by_channel[entry[0:2]].append(entry)
    qualified = []
    for entries in by_channel.values():
        rank = max(item[3] for item in entries)
        leaders = sorted({item for item in entries if item[3] == rank})
        if len(leaders) == 1:
            qualified.extend(leaders)
    kept, right = [], 0
    for entry in sorted(qualified,key=lambda item:(item[0],-item[1],-item[3])):
        if entry[0] >= right:
            kept.append(entry)
            right = entry[1]
    return kept


def expand(raw, aliases, locale, at):
    normalized_text, offsets = normalize_with_offsets(raw)
    excluded = {pos for clause in re.finditer(r'(?<![^\s；;,，、])(?:[-!]|排除:)[^\s；;,，、]+',normalized_text)
                for pos in range(clause.start(),clause.end())}
    profiled = [row for row in literal_matches(normalized_text,aliases,locale,at)
                if excluded.isdisjoint(range(row[0],row[1]))]
    evidence = []
    for left,right,term,rank in select_matches(profiled):
        span = (offsets[left][0],offsets[right-1][1])
        if evidence and span[0] < evidence[-1].stop:
            continue
        evidence.append(Span(*span,raw[slice(*span)],term,rank))
    dispatched = raw
    for token in reversed(evidence):
        dispatched = dispatched[:token.start]+' '+token.replacement+' '+dispatched[token.stop:]
    result = ' '.join(dispatched.split())
    if len(result)>640:
        raise Problem('QUERY_EXPANSION_TOO_LARGE')
    return result,tuple(evidence)


def signed_terms(sentence):
    punctuation = '\\s；;,，、'
    positives, negatives = {}, {}
    scanner = re.compile(f'(?P<direction>排除:|[-!]+)?(?P<value>[^{punctuation}]+)')
    for indexed in scanner.finditer(sentence):
        direction, fragment = indexed.groups()
        destination = negatives if direction else positives
        destination.update(dict.fromkeys(tokens(fragment)))
    return tuple(positives),tuple(negatives)

INLINE_FOCUS = re.compile(r'(?<!\S)孔数=([^，；、,;\s]+)')


def extract_focus(body, facts):
    qualifier = None
    filtered = dict(facts)
    for occurrence in INLINE_FOCUS.finditer(body):
        value = unicodedata.normalize('NFKC',occurrence[1])
        try:
            parsed = integer(int(value), 'holes')
        except (ValueError, OverflowError):
            raise Problem('INVALID_INLINE_HOLES', 'holes') from None
        if qualifier is not None and qualifier != parsed:
            raise Problem('CONFLICTING_INLINE_HOLES', 'holes')
        qualifier = parsed
    if qualifier is not None:
        if 'holes' in filtered and filtered['holes'] != qualifier:
            raise Problem('CONFLICTING_INLINE_HOLES', 'holes')
        filtered['holes'] = qualifier
    masked = INLINE_FOCUS.sub(lambda match: ' '*len(match[0]),body)
    return masked, filtered
