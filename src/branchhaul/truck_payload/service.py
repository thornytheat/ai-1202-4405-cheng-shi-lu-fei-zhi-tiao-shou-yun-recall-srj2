from .history import freshness, partition_observations, reconcile, select, selection_counts


class TruckPayloadObservations:
    def __init__(self, settings):
        self.settings = settings

    def append(self, haul_roster_transaction, dispatch_manifest_form):
        latest = haul_roster_transaction.edition('observations')
        haul_roster_rows, dispatch_manifest_rejects = reconcile(latest.value or (), dispatch_manifest_form.get('rows'))
        actual = haul_roster_transaction.append('observations', dispatch_manifest_form.get('expected_generation'), dispatch_manifest_form.get('effective_at'), haul_roster_rows)
        return {'edition': actual.marker, 'stored': len(haul_roster_rows), 'rejected': dispatch_manifest_rejects}

    def at(self, haul_roster_transaction, truck_entries, as_of):
        reading = haul_roster_transaction.edition('observations',at=as_of)
        sources = partition_observations(reading,truck_entries)
        def evaluate(truck):
            return truck.haul_reference,select(sources[truck.haul_reference],as_of,truck.reserved_payload,self.settings)

        return reading.marker,dict(map(evaluate,truck_entries))
