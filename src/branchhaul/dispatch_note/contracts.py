from dataclasses import dataclass

from ..storage import Problem, as_object, key


@dataclass(frozen=True)
class DispatchNoteAction:
    action_id: str
    request_id: str
    kind: str
    item_id: str
    note: str | None

    @classmethod
    def read(cls, dispatch_manifest_payload):
        haul_roster_row = as_object(dispatch_manifest_payload, 'feedback')
        description = key(haul_roster_row['note'], 'note', 400) if haul_roster_row.get('note') else None
        kind = key(haul_roster_row.get('kind'), 'kind')
        item = haul_roster_row.get('item_id')
        return cls(key(haul_roster_row.get('action_id'), 'action_id'), key(haul_roster_row.get('request_id'), 'request_id'),
                   kind, key(item, 'item_id') if item is not None else '', description)


@dataclass(frozen=True)
class DispatchNoteBinding:
    decision_versions: dict
    live_versions: dict
    retrieval_key: str

    def outdated(self, payload_observed):
        return sorted(section for section, expected in self.live_versions.items() if payload_observed.get(section) != expected)

    def describe(self):
        return {'query_editions': self.decision_versions, 'live_editions': self.live_versions,
                'retrieval_key': self.retrieval_key}
