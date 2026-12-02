from pathlib import Path
import json


ROOT = Path(__file__).resolve().parents[2]


def load_settings(directory=None):
    location = Path(directory) if directory else ROOT/'configs'/'policy.json'
    with location.open(encoding='utf-8') as handle:
        return json.load(handle)


def load_scenario(dirty=False):
    path = ROOT/'sample_data'/('operational_changes.json' if dirty else 'working_register.json')
    with path.open(encoding='utf-8') as handle:
        return json.load(handle)


def stage_initial(desk, haul_roster_data):
    with desk.ledger.transaction(writing=True) as haul_roster_transaction:
        if haul_roster_transaction.edition('catalog').generation:
            return False
        prepared = desk.catalog.stage(haul_roster_transaction, haul_roster_data['catalog'])
        if prepared['rejected']:
            raise ValueError('initial records failed validation')
        desk.catalog.publish(haul_roster_transaction, haul_roster_data['publication'])
        desk.rewrite.update(haul_roster_transaction, haul_roster_data['lexicon'])
        desk.policies.update(haul_roster_transaction, haul_roster_data['policy'])
        desk.features.append(haul_roster_transaction, haul_roster_data['observations'])
        if desk.experiments is not None:
            desk.experiments.update(haul_roster_transaction, haul_roster_data['experiment'])
    return True


def follow_changes(desk, updates):
    staged = desk.manage('stage', updates['catalog'])
    checked = {'feed': staged, 'publication': desk.manage('publish', updates['publication'])}
    for operation, field in [('lexicon','lexicon'), ('restrictions','policy'), ('observations','observations')]:
        checked[field] = desk.manage(operation, updates[field])
    if desk.experiments is not None and 'experiment' in updates:
        checked['experiment'] = desk.manage('experiment', updates['experiment'])
    return checked


def walkthrough(desk, dirty=False):
    normal = load_scenario()
    if not stage_initial(desk, normal):
        raise ValueError('the walkthrough starts with an empty data file')
    collection = normal['query']
    initial = desk.search(collection, 'reader')
    out = {'initial': initial}
    if dirty:
        updates = load_scenario(True)
        out['changes'] = follow_changes(desk, updates)
        out['current'] = desk.search(updates['query'], 'reader')
        with desk.ledger.transaction() as haul_roster_transaction:
            out['observed_versions'] = {truck_name: haul_roster_transaction.edition(truck_name).marker for truck_name in desk.streams}
    else:
        out['current'] = initial
    return out
