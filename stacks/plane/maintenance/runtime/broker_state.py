"""Read-only Phase 3 measurements; caller holds the Family shared lock.

snapshot(family, timeout=180, evidence=None) returns private state and raw stdout.
Pass an empty evidence list to retain commands and failed process streams. Persist
it privately, never log it: definitions include password hashes and parameters.
preserved(before, after, versions={}, flags={}, representations=(), vendor={})
compares state.
Versions map rabbitmq_version/erlang_version to exact (old, new) strings. Flags
map a named flag to exact (old row or None, new row or None), not ignored fields.
Only policy-definition-json permits equivalent encoded/object policy definitions.
vendor maps empty-vhost-limits/explicit-classic-default to named vhost lists,
and empty-cluster-tags to True. These require exactly 3.13.6 -> 4.2.9 and the
retained 2026-10-07 receipt's exact empty/default changes, not general tolerance.

Native source: rabbitmq/rabbitmq-server tags v3.13.6, v4.2.9, v4.3.6:
deps/rabbitmq_cli/lib/rabbitmq/cli/{ctl,diagnostics}/commands and formatters/json.ex;
deps/rabbit/src/{rabbit_definitions,rabbit_policy}.erl. JSON status has no node
field; fixed eval reads node(), never accepts caller-supplied Erlang expressions.
list_policies uses a JSON-encoded definition, whereas exports use an object.
No generic vendor tolerance is provided. Unsupported shapes stop advancement.

Cold archives remain authoritative for messages, password hashes and cookie.
These sequential observations require held producers/consumers for preservation;
they are neither an atomic snapshot nor task/authentication/recovery acceptance.
"""

import base64
import copy
import json
import math
import re
import subprocess
import time

from common import MaintenanceError, run

COUNTS = ('messages', 'messages_ready', 'messages_unacknowledged',
          'messages_persistent', 'consumers', 'message_bytes',
          'message_bytes_ready', 'message_bytes_unacknowledged')
QUEUE_FIELDS = ('name', 'type', 'durable', 'auto_delete', 'exclusive', 'arguments',
                'policy', 'operator_policy', 'state', *COUNTS)
BIND_FIELDS = ('source_name', 'source_kind', 'destination_name',
               'destination_kind', 'routing_key', 'arguments')
SCOPED = {
    'exchanges': ('name', 'type', 'durable', 'auto_delete', 'internal', 'arguments'),
    'permissions': ('user', 'configure', 'write', 'read'),
    'topic_permissions': ('user', 'exchange', 'write', 'read'),
    'bindings': BIND_FIELDS,
    'policies': ('vhost', 'name', 'pattern', 'apply-to', 'definition', 'priority'),
    'operator_policies': ('vhost', 'name', 'pattern', 'apply-to', 'definition', 'priority'),
    'queues': QUEUE_FIELDS,
}
IDENTITIES = {
    'exchanges': ('vhost', 'name'),
    'permissions': ('vhost', 'user'), 'topic_permissions': ('vhost', 'user', 'exchange'),
    'bindings': ('vhost', *BIND_FIELDS), 'policies': ('vhost', 'name'),
    'operator_policies': ('vhost', 'name'), 'queues': ('vhost', 'name'),
}
DEF_IDENTITIES = {
    'users': ('name',), 'vhosts': ('name',),
    'permissions': ('vhost', 'user'), 'topic_permissions': ('vhost', 'user', 'exchange'),
    'parameters': ('vhost', 'component', 'name'), 'global_parameters': ('name',),
    'policies': ('vhost', 'name'), 'queues': ('vhost', 'name'),
    'exchanges': ('vhost', 'name'),
    'bindings': ('vhost', 'source', 'destination', 'destination_type', 'routing_key', 'arguments'),
}
NODE_QUERY = ('#{node => atom_to_binary(node(), utf8), default_queue_type => '
              'rabbit_queue_type:short_alias_of(rabbit_queue_type:default())}.')


def require(condition):
    if not condition:
        raise MaintenanceError('Broker measurement contract failed; private evidence requires review')


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def decode(output):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result)
            result[key] = value
        return result
    def invalid(_):
        require(False)
    return json.loads(output, object_pairs_hook=pairs, parse_constant=invalid)


def ordered(rows, keys):
    require(type(rows) is list)
    indexed = {}
    for row in rows:
        require(type(row) is dict and all(key in row for key in keys))
        identity = encoded([row[key] for key in keys])
        require(identity not in indexed)
        indexed[identity] = row
    return [indexed[key] for key in sorted(indexed)]


def strings(value):
    require(type(value) is list and all(type(item) is str for item in value))
    require(len(value) == len(set(value)))
    return sorted(value)


def rows(value, fields):
    require(type(value) is list)
    for row in value:
        require(type(row) is dict and set(row) == set(fields))
    return value


def arguments(value):
    require(type(value) is list)
    keys = []
    for item in value:
        require(type(item) is list and len(item) == 3 and type(item[0]) is str and type(item[1]) is str)
        keys.append(item[0])
    require(len(keys) == len(set(keys)))


def validate(state):
    """Validate saved measurements too; JSON equality must not equate bool/int."""
    require(type(state) is dict and set(state) == {
        'hostname', 'node', 'cookie_hash', 'rabbitmq_version', 'erlang_version',
        'vhosts', 'users', 'flags', 'definitions', 'default_queue_type', *SCOPED})
    for key in ('hostname', 'node', 'cookie_hash', 'rabbitmq_version', 'erlang_version'):
        require(type(state[key]) is str and bool(state[key]))
    require(re.fullmatch(r'[a-zA-Z0-9_-]+@' + re.escape(state['hostname']), state['node']) is not None)
    require(state['default_queue_type'] in {'classic', 'quorum', 'stream'})
    require(re.fullmatch(r'\d+\.\d+\.\d+', state['rabbitmq_version']) is not None)
    require(re.match(r'^Erlang/OTP [0-9]+ \[erts-[0-9.]+\]', state['erlang_version']) is not None)
    require(len(base64.b64decode(state['cookie_hash'], validate=True)) == 16)
    vhosts = rows(state['vhosts'], ('name',))
    require(vhosts and all(type(row['name']) is str and row['name'] for row in vhosts))
    state['vhosts'] = ordered(vhosts, ('name',))
    names = {row['name'] for row in vhosts}
    users = rows(state['users'], ('user', 'tags'))
    for row in users:
        require(type(row['user']) is str and bool(row['user']))
        row['tags'] = strings(row['tags'])
    state['users'] = ordered(users, ('user',))
    user_names = {row['user'] for row in users}
    for category, fields in SCOPED.items():
        items = rows(state[category], (*fields, *(() if 'vhost' in fields else ('vhost',))))
        for row in items:
            require(row['vhost'] in names)
            if category in {'permissions', 'topic_permissions'}:
                require(row['user'] in user_names)
                require(all(type(row[key]) is str for key in fields))
            elif category == 'queues':
                require(all(type(row[key]) is int and row[key] >= 0 for key in COUNTS))
                require(all(type(row[key]) is bool for key in ('durable', 'auto_delete', 'exclusive')))
                require(all(type(row[key]) is str for key in ('name', 'type', 'state', 'policy', 'operator_policy')))
                require(row['type'] in {'classic', 'quorum', 'stream'} and row['state'] in {'running', 'idle', 'flow'})
                require(row['messages'] == row['messages_ready'] + row['messages_unacknowledged'])
                require(row['message_bytes'] == row['message_bytes_ready'] + row['message_bytes_unacknowledged'])
                require(row['messages_persistent'] <= row['messages'])
                arguments(row['arguments'])
            elif category == 'exchanges':
                require(type(row['name']) is str and type(row['type']) is str)
                require(all(type(row[key]) is bool for key in ('durable', 'auto_delete', 'internal')))
                arguments(row['arguments'])
            elif category in {'policies', 'operator_policies'}:
                require(all(type(row[key]) is str for key in ('name', 'pattern', 'apply-to')))
                require(type(row['priority']) is int)
                definition = decode(row['definition']) if type(row['definition']) is str else row['definition']
                require(type(definition) is dict)
            else:
                require(all(type(row[key]) is str for key in BIND_FIELDS[:-1]))
                arguments(row['arguments'])
                require(row['source_kind'] == 'exchange' and row['destination_kind'] in {'queue', 'exchange'})
        state[category] = ordered(items, IDENTITIES[category])
    flags = rows(state['flags'], ('name', 'state', 'stability', 'provided_by', 'desc', 'doc_url'))
    for row in flags:
        require(all(type(value) is str for value in row.values()))
        require(bool(row['name']))
        require(row['state'] in {'enabled', 'disabled', 'state_changing', 'unavailable'})
        require(row['state'] != 'state_changing')
        require(row['stability'] in {'stable', 'experimental', 'required', 'deprecated'})
    state['flags'] = ordered(flags, ('name',))
    definitions = state['definitions']
    require(type(definitions) is dict and set(DEF_IDENTITIES) <= set(definitions))
    for key in ('rabbit_version', 'rabbitmq_version'):
        require(definitions.get(key) == state['rabbitmq_version'])
    for category, keys in DEF_IDENTITIES.items():
        definitions[category] = ordered(definitions[category], keys)
        for row in definitions[category]:
            require(all(type(row[key]) is str for key in keys if key != 'arguments'))
            if 'vhost' in row:
                require(row['vhost'] in names)
    require({row['name'] for row in definitions['vhosts']} == names)
    require({row['name'] for row in definitions['users']} == user_names)
    for row in definitions['vhosts']:
        require(type(row.get('metadata')) is dict and (row.get('limits') == [] or type(row.get('limits')) is dict))
    for category in ('permissions', 'topic_permissions'):
        require(encoded(definitions[category]) == encoded(state[category]))
    measured = {(row['vhost'], row['name']): row for row in state['queues'] if not row['exclusive']}
    require(set(measured) == {(row['vhost'], row['name']) for row in definitions['queues']})
    for row in definitions['queues']:
        require(type(row.get('arguments')) is dict)
        for key in ('durable', 'auto_delete'):
            require(type(row.get(key)) is bool and row[key] == measured[row['vhost'], row['name']][key])
    for row in definitions['users']:
        require(type(row.get('password_hash')) is str and type(row.get('hashing_algorithm')) is str)
        base64.b64decode(row['password_hash'], validate=True)
        row['tags'] = strings(row['tags'])
        require(row['tags'] == next(user['tags'] for user in users if user['user'] == row['name']))
    encoded(state)
    return state


def owned(family):
    value = family.inspect().get('plane-mq')
    require(type(value) is dict and value['State']['Running'] is True and
            value['State']['OOMKilled'] is False and value['State']['Status'] == 'running' and
            value['State'].get('Health', {}).get('Status') not in {'starting', 'unhealthy'})
    require(re.fullmatch(r'[0-9a-f]{64}', value['Id']) is not None)
    hostname = value['Config']['Hostname']
    require(type(hostname) is str and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9.-]*', hostname) is not None)
    env = value['Config'].get('Env', [])
    require(type(env) is list and all(type(item) is str for item in env))
    configured = [item.split('=', 1)[1] for item in env if item.startswith('RABBITMQ_NODENAME=')]
    require(len(configured) <= 1)
    node = configured[0] if configured else 'rabbit@' + hostname
    require(re.fullmatch(r'[a-zA-Z0-9_-]+@' + re.escape(hostname), node) is not None)
    long = [item.split('=', 1)[1] for item in env if item.startswith('RABBITMQ_USE_LONGNAME=')]
    require(len(long) <= 1 and (not long or long[0] in {'true', 'false'}))
    started = value['State']['StartedAt']
    require(type(started) is str and bool(started))
    return value['Id'], hostname, node, bool(long and long[0] == 'true'), started


def snapshot(family, *, timeout=180, evidence=None):
    """Execute only read queries in the exact owned container; never retry/mutate."""
    require(type(timeout) is int and 1 <= timeout <= 600)
    raw = [] if evidence is None else evidence
    require(type(raw) is list and not raw)
    deadline = time.monotonic() + timeout
    try:
        container, hostname, node, longname, started = owned(family)
        def command(tool, name, *args):
            seconds = deadline - time.monotonic()
            require(seconds > 0)
            argv = ['docker', 'exec', container, tool, '-q', '-n', node,
                    '--timeout', str(max(1, math.ceil(min(seconds, 30)))),
                    '--format=json' if name == 'export_definitions' else '--formatter=json']
            if longname:
                argv.append('--longnames')
            argv.extend((name, *args))
            try:
                output = run(argv, timeout=min(seconds, 35))
                raw.append({'command': argv, 'stdout': output})
                value = decode(output)
                if name == 'eval':
                    require(type(value) is dict and set(value) == {'node', 'result', 'value'}
                            and value['node'] == node and value['result'] == 'ok')
                    value = value['value']
                require(time.monotonic() < deadline)
                return value
            except MaintenanceError as error:
                cause = error.__cause__
                if isinstance(cause, (subprocess.CalledProcessError, subprocess.TimeoutExpired)):
                    streams = {}
                    for key in ('stdout', 'stderr'):
                        data = getattr(cause, key, None) or b''
                        data = data.encode() if isinstance(data, str) else data
                        streams[key + '_base64'] = base64.b64encode(data).decode()
                    raw.append({'command': argv, 'failed': True,
                                'returncode': getattr(cause, 'returncode', None), **streams})
                raise
            finally:
                family.check_outside()
        identity = command('rabbitmqctl', 'eval', NODE_QUERY)
        require(type(identity) is dict and set(identity) == {'node', 'default_queue_type'} and identity['node'] == node)
        ready = command('rabbitmq-diagnostics', 'check_running')
        require(ready == {'message': 'RabbitMQ on node ' + node + ' is fully booted and running'})
        require(command('rabbitmq-diagnostics', 'check_local_alarms') == {'result': 'ok'})
        status = command('rabbitmq-diagnostics', 'status')
        require(type(status) is dict and status['alarms'] == [] and status['is_under_maintenance'] is False)
        cookie = command('rabbitmq-diagnostics', 'erlang_cookie_hash')
        require(type(cookie) is dict and set(cookie) == {'result', 'value'} and cookie['result'] == 'ok')
        state = {'hostname': hostname, 'node': node, 'cookie_hash': cookie['value'],
                 'default_queue_type': identity['default_queue_type'],
                 'rabbitmq_version': status['rabbitmq_version'], 'erlang_version': status['erlang_version'],
                 'vhosts': command('rabbitmqctl', 'list_vhosts', 'name'),
                 'users': command('rabbitmqctl', 'list_users'),
                 'flags': command('rabbitmqctl', 'list_feature_flags',
                                  'name', 'state', 'stability', 'provided_by', 'desc', 'doc_url')}
        vhosts = ordered(rows(state['vhosts'], ('name',)), ('name',))
        for category, fields in SCOPED.items():
            state[category] = []
            for vhost in vhosts:
                require(type(vhost['name']) is str and bool(vhost['name']))
                columns = fields if category in {'bindings', 'queues', 'exchanges'} else ()
                result = rows(command('rabbitmqctl', 'list_' + category,
                                      '--vhost', vhost['name'], *columns), fields)
                require(all('vhost' not in row or row['vhost'] == vhost['name'] for row in result))
                state[category].extend({**row, 'vhost': vhost['name']} for row in result)
        # Native '-' bypasses the file removal/write branch, including /dev/stdout.
        state['definitions'] = command('rabbitmqctl', 'export_definitions', '-')
        require(owned(family) == (container, hostname, node, longname, started))
        require(ordered(rows(command('rabbitmqctl', 'list_vhosts', 'name'), ('name',)), ('name',)) == vhosts)
        require(command('rabbitmqctl', 'eval', NODE_QUERY) == identity)
        return {'state': validate(state), 'raw': raw}
    except (MaintenanceError, KeyError, TypeError, ValueError, OverflowError):
        raise MaintenanceError('Read-only broker inventory failed; retain private evidence, no automatic retry') from None
    finally:
        try:
            family.check_outside()
        except MaintenanceError:
            raise MaintenanceError('Broker outside-state fence failed; private review required') from None


def vendor_export(prior, actual, rules):
    """Receipt 2026-10-07: named, directional, exact vendor-owned additions only.

    Official v4.2.9 recovery adds the default type; its native empty cluster_tags
    export uses [], not a populated user-owned tag mapping.
    """
    require(type(rules) is dict and set(rules) <= {
        'empty-vhost-limits', 'explicit-classic-default', 'empty-cluster-tags'})
    require((prior['rabbitmq_version'], actual['rabbitmq_version']) == ('3.13.6', '4.2.9'))
    old = {row['name']: row for row in prior['definitions']['vhosts']}
    new = {row['name']: row for row in actual['definitions']['vhosts']}
    for rule in ('empty-vhost-limits', 'explicit-classic-default'):
        if rule not in rules:
            continue
        names = strings(rules[rule])
        require(names and set(names) <= set(old) & set(new))
        for name in names:
            if rule == 'empty-vhost-limits':
                require(old[name]['limits'] == [] and new[name]['limits'] == {})
                old[name]['limits'] = {}
            else:
                require(prior['default_queue_type'] == actual['default_queue_type'] == 'classic')
                metadata = old[name]['metadata']
                require(type(metadata) is dict and 'default_queue_type' not in metadata)
                require(encoded(new[name]['metadata']) == encoded({**metadata, 'default_queue_type': 'classic'}))
                metadata['default_queue_type'] = 'classic'
    if 'empty-cluster-tags' in rules:
        require(rules['empty-cluster-tags'] is True)
        rows_old, rows_new = prior['definitions']['global_parameters'], actual['definitions']['global_parameters']
        require(not any(row['name'] == 'cluster_tags' for row in rows_old))
        require([row for row in rows_new if row['name'] == 'cluster_tags'] == [{'name': 'cluster_tags', 'value': []}])
        rows_old.append({'name': 'cluster_tags', 'value': []})
        prior['definitions']['global_parameters'] = ordered(rows_old, ('name',))


def preserved(before, after, *, versions=None, flags=None, representations=(), vendor=None):
    """Compare state dictionaries, never raw status's changing PID/uptime/memory."""
    try:
        prior, actual = validate(copy.deepcopy(before)), validate(copy.deepcopy(after))
        vendor = {} if vendor is None else vendor
        require(type(vendor) is dict)
        if vendor:
            vendor_export(prior, actual, vendor)
        versions = {} if versions is None else versions
        flags = {} if flags is None else flags
        require(type(versions) is dict and type(flags) is dict)
        require(set(versions) <= {'rabbitmq_version', 'erlang_version'})
        require(type(representations) in {tuple, list} and
                len(representations) == len(set(representations)) and
                set(representations) <= {'policy-definition-json'})
        for key, pair in versions.items():
            require(type(pair) in {tuple, list} and len(pair) == 2 and
                    all(type(value) is str and value for value in pair) and pair[0] != pair[1])
            require((prior[key], actual[key]) == tuple(pair))
            prior[key] = actual[key]
            if key == 'rabbitmq_version':
                for field in ('rabbit_version', 'rabbitmq_version'):
                    prior['definitions'][field] = actual['definitions'][field]
        old_flags = {row['name']: row for row in prior['flags']}
        new_flags = {row['name']: row for row in actual['flags']}
        for name, pair in flags.items():
            require(type(name) is str and type(pair) in {tuple, list} and len(pair) == 2)
            require(encoded([old_flags.get(name), new_flags.get(name)]) == encoded(list(pair)))
            require(encoded(pair[0]) != encoded(pair[1]))
            if pair[1] is None:
                old_flags.pop(name)
            else:
                old_flags[name] = copy.deepcopy(pair[1])
        prior['flags'] = ordered(list(old_flags.values()), ('name',))
        if 'policy-definition-json' in representations:
            for state in (prior, actual):
                for category in ('policies', 'operator_policies'):
                    for row in state[category]:
                        if type(row['definition']) is str:
                            row['definition'] = decode(row['definition'])
        require(encoded(prior) == encoded(actual))
    except (MaintenanceError, KeyError, TypeError, ValueError, OverflowError):
        raise MaintenanceError('Broker preservation refused; private evidence differs or is invalid') from None
    return {'preserved': True, 'versions': copy.deepcopy(versions),
            'feature_flags': sorted(flags), 'representations': list(representations), 'vendor': copy.deepcopy(vendor)}
