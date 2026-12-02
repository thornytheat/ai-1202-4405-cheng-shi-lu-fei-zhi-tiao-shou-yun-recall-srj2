from ..storage import fingerprint
from .contracts import HaulSourcesMatch, HaulSourcesRetrieval
from .matching import channel_counts, fractions, fused, hit_spans, inspect, lexical, prepared, secondary


class HaulSourcesFinder:
    def __init__(self, settings):
        self.settings = settings

    def search(self, collection_terms, truck_entries, versions):
        # The key describes the filtered index, not any hidden documents or other requests.
        cue = tuple(dict.fromkeys((*collection_terms.terms, *collection_terms.context_terms)))
        support = [truck.haul_reference for truck in truck_entries]
        context = fingerprint({'query': cue, 'index_inputs': versions, 'eligible': sorted(support)})
        if not truck_entries:
            return HaulSourcesRetrieval((), context, {}, 'all_candidates_filtered')
        postings, lengths = prepared(tuple(truck_entries), fingerprint(versions))
        phrase = lexical(postings, lengths, cue)
        extra = secondary(collection_terms, truck_entries, cue)
        head = self.settings['per_channel']
        channels = {'terms': phrase, 'ordered_titles': extra}
        if collection_terms.context_terms and not set(collection_terms.context_terms) <= set(collection_terms.terms):
            channels['prior_turn'] = lexical(postings, lengths, collection_terms.context_terms)
        return self.combine(channels, set(support), (postings,lengths), cue, context, head, collection_terms, truck_entries)

    def combine(self, channels, conversion_permitted, index, cue, context, head, collection_terms, truck_entries):
        haul_roster_rows = fused(channels, conversion_permitted, self.settings['rrf_floor'], head)
        portion = fractions(index[0], cue, haul_roster_rows)
        picks = []
        for truck_reference, values in haul_roster_rows.items():
            relevance = sum(values[channel] * self.settings['weights'].get(channel, 1.0) for channel in values)
            picks.append(HaulSourcesMatch(truck_reference, tuple(sorted(values.items())), relevance, portion.get(truck_reference, 0.0)))
        picks.sort(key=lambda item: (-item.relevance, -item.coverage, item.haul_reference))
        dispatch_manifest_issued = tuple(picks[:self.settings['candidate_limit']])
        counts = channel_counts(haul_roster_rows, channels)
        return HaulSourcesRetrieval(dispatch_manifest_issued, context, counts, None if dispatch_manifest_issued else 'no_relevant_terms',
                         inspect(collection_terms,index,dispatch_manifest_issued,truck_entries) | {'title_matches':hit_spans(truck_entries,dispatch_manifest_issued,cue)})
