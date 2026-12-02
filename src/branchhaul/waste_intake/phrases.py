from collections import defaultdict
from unicodedata import category

from .contracts import WasteIntakeLexeme, fold


def tokenize(text):
    from itertools import groupby

    letters = []
    start = 0
    output = []
    for right in range(1,len(text)+1):
        if right < len(text) and (category(text[right]).startswith('M') or text[right:right+1] == '\u200d'):
            continue
        letters.extend((start,right,char) for char in fold(text[start:right]))
        start = right
    for connected, stream in groupby(letters,key=lambda item: item[-1].isascii() and item[-1].isalnum()):
        segment = tuple(stream)
        if connected:
            output.append(WasteIntakeLexeme(''.join(item[-1] for item in segment),segment[0][0],segment[-1][1]))
        else:
            output.extend(WasteIntakeLexeme(ch,i,j) for i,j,ch in segment if ch.isalnum() or category(ch)[0]=='S')
    return tuple(output)


def token_values(text):
    return tuple(token.text for token in tokenize(text))


def match_table(tokens, rules):
    store = defaultdict(list)
    for rule in rules:
        terms = token_values(rule.source)
        if terms:
            store[terms[-1]].append((terms,rule))
    load_result = defaultdict(list)
    right_edge = len(tokens)
    labels = tuple(truck_record.text for truck_record in tokens)
    while right_edge:
        if right_edge == len(tokens) or tokens[right_edge-1].end <= tokens[right_edge].start:
            for words,related in store.get(labels[right_edge-1], ()):
                begin = right_edge - len(words)
                if begin >= 0 and words == labels[begin:right_edge] and (
                        begin == 0 or tokens[begin-1].end <= tokens[begin].start):
                    load_result[begin].append((right_edge,related))
        right_edge -= 1
    return load_result


def compile_rules(haul_roster_rows):
    active = {}
    for rule in haul_roster_rows:
        signature = (rule.scope, token_values(rule.source))
        old = active.get(signature)
        if old is None or (-rule.priority, rule.target, rule.source) < (-old.priority, old.target, old.source):
            active[signature] = rule
    return tuple(active[k] for k in sorted(active))


def rewrite_spans(tokens, rules):
    """Resolve names at their trailing qualifier, avoiding overlapping shorter labels."""
    by_end = defaultdict(list)
    for start, possible in match_table(tokens, rules).items():
        for end, rule in possible:
            by_end[end].append((start, rule))
    load_result = []
    right = len(tokens)
    while right:
        if not by_end.get(right):
            right -= 1
            continue
        left, alias = sorted(by_end[right], key=lambda pair: (pair[0], -pair[1].priority, pair[1].target))[0]
        load_result.append((tokens[left].start, tokens[right-1].end, alias.target))
        right = left
    return list(reversed(load_result))
