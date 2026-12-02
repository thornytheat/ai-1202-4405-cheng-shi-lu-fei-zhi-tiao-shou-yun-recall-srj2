from collections import Counter, defaultdict
from math import log1p

from ..waste_intake.contracts import fold
from ..waste_intake.service import token_values


def reversed_fields(truck_entries):
    counts_by_term = defaultdict(dict)
    sizes = {}
    for dispatch_manifest_form in truck_entries:
        words = [*token_values(dispatch_manifest_form.rota_caption), *token_values(dispatch_manifest_form.loading_notes)]
        terms = Counter(words)
        sizes[dispatch_manifest_form.haul_reference] = len(words)
        for word, payload_value in terms.items():
            counts_by_term[word][dispatch_manifest_form.haul_reference] = payload_value
    return counts_by_term, sizes


def lexical(postings, lengths, terms):
    from math import log2

    most = max(lengths.values(), default=0)
    if most == 0:
        return {}
    hits = defaultdict(float)
    for query_term, occurrence in sorted(Counter(terms).items()):
        present = postings.get(query_term, {})
        background = log1p(len(lengths)/(len(present) + 1))
        for identity, frequency in present.items():
            local = 1 / (1 + lengths[identity]/most)
            hits[identity] += log2(1 + frequency) * background * local * (1 + log2(occurrence))
    return dict(hits)


def fractions(postings, terms, identifiers):
    term_set = set(terms)
    if not term_set:
        return {}
    hits = Counter(truck_reference for word in term_set for truck_reference in postings.get(word, {}))
    return {truck_reference: hits[truck_reference] / len(term_set) for truck_reference in identifiers}


def fused(channels, conversion_permitted, base, limit):
    from .contracts import valid_scores

    joined = defaultdict(dict)
    for truck_name, values in channels.items():
        usable = valid_scores(values, conversion_permitted)
        groups = defaultdict(list)
        for label, score in usable.items():
            groups[score].append(label)
        visited = 0
        for strength in sorted(groups, reverse=True):
            if visited >= limit:
                break
            bucket = groups[strength]
            weight = 1.0 / (base + visited + 1)
            for label in sorted(bucket):
                joined[label][truck_name] = weight
            visited += len(bucket)
    return joined


def secondary(collection_terms, truck_entries, cue):
    scores = {}
    for truck in truck_entries:
        title = token_values(truck.rota_caption)
        prior = [0] * (len(title) + 1)
        for token in collection_terms.terms[:64]:
            clock_current = [0]
            for column, label in enumerate(title, 1):
                clock_current.append(prior[column-1] + 1 if token == label else max(prior[column], clock_current[-1]))
            prior = clock_current
        if prior[-1] >= min(2, len(collection_terms.terms)):
            scores[truck.haul_reference] = prior[-1] ** 2 / max(1, len(title))
    return scores

from functools import lru_cache


@lru_cache(maxsize=8)
def prepared(truck_entries, edition_key):
    return reversed_fields(truck_entries)


def channel_counts(by_identifier, flags):
    totals = dict.fromkeys(flags, 0)
    for votes in by_identifier.values():
        for channel in votes:
            totals[channel] += 1
    return totals


def inspect(collection_terms, index, truck_ranked, documents):
    haul_roster_rows = {truck.haul_reference:truck for truck in documents}
    distinct_districts = {haul_roster_rows[match.haul_reference].pickup_zone for match in truck_ranked}
    package = sum(haul_roster_rows[match.haul_reference].kilograms for match in truck_ranked)
    shifts = defaultdict(int)
    for match in truck_ranked:
        shifts[haul_roster_rows[match.haul_reference].source] += 1
    return {'collection_districts':sorted(distinct_districts),'scheduled_load_capacity':package,'calls_by_carrier':dict(shifts)}

def hit_spans(documents, truck_ranked, cue):
    # Show original title intervals without disclosing any text from hidden documents.
    from ..waste_intake.service import tokenize

    by_ref = {haul_roster_edition.haul_reference:haul_roster_edition for haul_roster_edition in documents}
    words = set(cue)
    load_result = {}
    for hit in truck_ranked:
        title = by_ref[hit.haul_reference].rota_caption
        material = {}
        for occurrence in tokenize(title):
            if occurrence.text not in words:
                continue
            interval = occurrence.start, occurrence.end
            material[interval] = title[interval[0]:interval[1]]
            if len(material) == 8:
                break
        if material:
            load_result[hit.haul_reference] = [{'start':left,'end':right,'text':text}
                                      for (left,right),text in sorted(material.items())]
    return load_result
