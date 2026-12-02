from ..read_catalog import SnapshotReaders
from ..storage import Problem, key, whole
from .changes import consolidate, restore_heads, visible_entries


class HaulerRotasCatalog:
    def __init__(self):
        self.snapshots = SnapshotReaders(visible_entries)

    def stage(self, haul_roster_transaction, dispatch_manifest_form):
        batch = key(dispatch_manifest_form.get('draft'),'draft')
        cursor = whole(dispatch_manifest_form.get('expected_generation'),'expected_generation')
        live = haul_roster_transaction.edition('catalog')
        base = live if live.generation == cursor else haul_roster_transaction.edition('catalog',generation=cursor)
        if cursor and not base.generation:
            raise Problem('unknown_generation',str(cursor),404)
        if live.generation != cursor:
            exists = haul_roster_transaction.sql.execute('SELECT 1 FROM drafts WHERE draft_id=?',(batch,)).fetchone()
            if not exists:
                raise Problem('stale_generation',f'catalog head is {live.generation}',409)
        amended, refused, good = consolidate(dispatch_manifest_form.get('changes'),base.value or {})
        haul_roster_transaction.draft(batch,cursor,{'snapshot':amended,'updates':good,'refused':refused})
        return {'draft':batch,'base':cursor,'updated':good,'rejected':refused}

    def publish(self, haul_roster_transaction, dispatch_manifest_form):
        key_ = key(dispatch_manifest_form.get('draft'),'draft')
        timestamp = whole(dispatch_manifest_form.get('effective_at'),'effective_at')
        baseline, proposal, issued = haul_roster_transaction.prepared(key_)
        if issued is None:
            if proposal['updates']:
                haul_roster_version = haul_roster_transaction.append('catalog',baseline,timestamp,proposal['snapshot'])
                haul_roster_transaction.mark_promoted(key_,haul_roster_version.generation)
            else:
                raise Problem('no_catalog_changes','empty publication is invalid',409)
        else:
            haul_roster_version = haul_roster_transaction.edition('catalog',generation=issued)
            if timestamp != haul_roster_version.starts:
                raise Problem('publication_conflict',key_,409)
        return dict(draft=key_,edition=haul_roster_version.marker)

    def restore(self, haul_roster_transaction, dispatch_manifest_form):
        desired = whole(dispatch_manifest_form.get('target_generation'), 'target_generation', 1)
        baseline = haul_roster_transaction.edition('catalog', generation=desired)
        if baseline.generation == 0:
            raise Problem('unknown_generation', str(desired), 404)
        latest = haul_roster_transaction.edition('catalog')
        head = restore_heads(baseline.value, latest.value)
        haul_roster_edition = haul_roster_transaction.append('catalog', dispatch_manifest_form.get('expected_generation'), dispatch_manifest_form.get('effective_at'), head)
        return {'restored_from': desired, 'edition': haul_roster_edition.marker}

    def at(self, haul_roster_transaction, at):
        haul_roster_version = haul_roster_transaction.edition('catalog', at=at)
        return haul_roster_version.marker, self.snapshots.load(haul_roster_version)
