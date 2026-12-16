"""Schema-job ledger allocation is intentional; unrelated sequences stay exact."""

from common import MaintenanceError

KEY = 'sequence:django_migrations_id_seq'


def prove(before_fingerprints, after_fingerprints, before_rows, after_rows, sequence):
    prior = {k: v for k, v in before_fingerprints.items() if k.startswith('sequence:') and k != KEY}
    current = {k: v for k, v in after_fingerprints.items() if k.startswith('sequence:') and k != KEY}
    if prior != current or KEY not in before_fingerprints or KEY not in after_fingerprints:
        raise MaintenanceError('Unrelated sequence changed or migration sequence missing')
    old, new = before_rows['django_migrations'], after_rows['django_migrations']
    if not old or not new or any(type(r.get('id')) is not int or r['id'] <= 0 for r in old + new):
        raise MaintenanceError('Typed nonempty migration ledger required')
    by_id = {r['id']: r for r in new}
    if len(by_id) != len(new) or any(by_id.get(r['id']) != r for r in old):
        raise MaintenanceError('Prior migration ledger rows changed')
    added = [r for r in new if r['id'] not in {p['id'] for p in old}]
    old_max, new_max = max(r['id'] for r in old), max(r['id'] for r in new)
    if any(r['id'] <= old_max for r in added) or new_max != old_max + len(added):
        raise MaintenanceError('Migration ledger allocation is not the exact appended job records')
    if (type(sequence) is not list or len(sequence) != 1 or set(sequence[0]) != {'last_value', 'log_cnt', 'is_called'}
            or type(sequence[0]['last_value']) is not int or sequence[0]['last_value'] != new_max
            or sequence[0]['is_called'] is not True or type(sequence[0]['log_cnt']) is not int
            or sequence[0]['log_cnt'] < 0):
        raise MaintenanceError('Native migration sequence does not match the actual ledger')
    return {'prior_ledger_rows_exact': True, 'unrelated_sequences_exact': True,
            'appended_migrations': len(added), 'native_ledger_cursor': new_max}
