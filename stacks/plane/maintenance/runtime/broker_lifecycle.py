"""Named transient control lifecycle, never general missing-topology tolerance."""

import copy

import broker_state as Q
from common import MaintenanceError

CONTROL_TYPES = {'celery.pidbox': 'fanout', 'reply.celery.pidbox': 'direct'}


def before_writers(before, after, **changes):
    """Prove persistent state while recording specific control redeclarations due.

    Both raw inputs remain untouched. Full preservation must subsequently pass
    with real worker/control startup, not this projected pre-writer measurement.
    """
    original, actual = Q.validate(copy.deepcopy(before)), Q.validate(copy.deepcopy(after))
    new = {(e['vhost'], e['name']) for e in actual['exchanges']}
    pending = []
    for row in list(original['exchanges']):
        identity = row['vhost'], row['name']
        if identity in new or row['name'] not in CONTROL_TYPES:
            continue
        expected = {'vhost': row['vhost'], 'name': row['name'], 'type': CONTROL_TYPES[row['name']],
                    'durable': False, 'auto_delete': False, 'internal': False, 'arguments': []}
        # Native definitions omit internal; the live list independently proves False.
        exported = {key: value for key, value in expected.items() if key != 'internal'} | {'arguments': {}}
        old_exports = [e for e in original['definitions']['exchanges']
                       if (e['vhost'], e['name']) == identity]
        new_exports = [e for e in actual['definitions']['exchanges']
                       if (e['vhost'], e['name']) == identity]
        referenced = [b for b in original['bindings'] if b['vhost'] == row['vhost'] and
                      (b['source_name'] == row['name'] or
                       b['destination_kind'] == 'exchange' and b['destination_name'] == row['name'])]
        exported_bindings = [b for b in original['definitions']['bindings'] if b['vhost'] == row['vhost'] and
                             (b['source'] == row['name'] or
                              b['destination_type'] == 'exchange' and b['destination'] == row['name'])]
        if row != expected or old_exports != [exported] or new_exports or referenced or exported_bindings:
            raise MaintenanceError('Control absence is not the exact unbound non-durable upstream declaration')
        original['exchanges'].remove(row)
        original['definitions']['exchanges'].remove(exported)
        pending.append(expected)
    proof = Q.preserved(original, actual, **changes)
    return {'persistent_auth_topology_and_messages_exact': True,
            'transient_control_redeclarations_pending': pending,
            'full_preservation_completed': not pending, 'comparison': proof}


def after_ack(before, fixture):
    """Expected state after consuming precisely the retained synthetic message."""
    result = Q.validate(copy.deepcopy(before))
    queues = [q for q in result['queues'] if (q['vhost'], q['name']) == (fixture['vhost'], fixture['queue'])]
    if len(queues) != 1:
        raise MaintenanceError('Expected fixture queue is missing/duplicated')
    queue = queues[0]
    fields = {'messages': 1, 'messages_ready': 1, 'messages_unacknowledged': 0,
              'messages_persistent': 1, 'consumers': 0, 'message_bytes': fixture['body_length'],
              'message_bytes_ready': fixture['body_length'], 'message_bytes_unacknowledged': 0}
    if any(type(queue[k]) is not int or queue[k] != v for k, v in fields.items()):
        raise MaintenanceError('Expected state is not the proved retained fixture')
    queue.update({key: 0 for key in fields})
    return result
