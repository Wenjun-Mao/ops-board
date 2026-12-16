"""Named Created-app Engine serialization defaults, never global raw filtering.

Decision: Engine creates container files/security profile and endpoint metadata
on first native start, not Compose create. Bind an independently reviewed actual
daemon/network context, permit only exact generated defaults on the selected
Created app, then retain them as immutable raw statics. Existing initialized
INFRA has no such exception. Raw unknown fields remain bound elsewhere.
This bounded implementation admits only attested AppArmor/docker-default and
json-file default logging. Other defaults require a separate named contract.
Caller supplies real Engine/network inspections; native qualification pending.
"""

import copy
import ipaddress
from pathlib import PurePosixPath
import re

from common import docker_json
import root_family as R

ENGINE_FIELDS = {'DockerRootDir', 'SecurityOptions', 'LoggingDriver'}
PATH_SUFFIXES = {'HostnamePath': 'hostname', 'HostsPath': 'hosts', 'ResolvConfPath': 'resolv.conf'}
PATH_FIELDS = set(PATH_SUFFIXES) | {'LogPath', 'AppArmorProfile'}


def security_options(values):
    """Parse named Engine options while the attestation retains their full raw list."""
    R.require(type(values) is list, 'Typed Engine security options required')
    result = {}
    for option in values:
        R.require(type(option) is str, 'Engine security option must be a string')
        fields = {}
        for token in option.split(','):
            R.require(token.count('=') == 1, 'Malformed Engine security option token')
            key, value = token.split('=')
            R.require(re.fullmatch(r'[a-z][a-z0-9_-]*', key) and re.fullmatch(r'[^,\s=]+', value)
                      and key not in fields, 'Duplicate or malformed Engine security option field')
            fields[key] = value
        R.require('name' in fields and fields['name'] not in result, 'Missing or duplicate Engine security option name')
        result[fields['name']] = fields
    return result


def network_static(value, *, require_usage=True):
    """Bind definition/identity; endpoint membership and typed usage are dynamic."""
    result = copy.deepcopy({key: item for key, item in value.items() if key != 'Containers'})
    status = result.get('Status', {})
    R.require(type(status) is dict, 'Native network status must be a mapping')
    ipam = status.get('IPAM', {})
    R.require(type(ipam) is dict, 'Native network status IPAM must be a mapping')
    subnets = ipam.get('Subnets', {})
    R.require(type(subnets) is dict, 'Native network status subnets must be a mapping')
    for subnet, counters in subnets.items():
        if type(counters) is dict and not require_usage and not {'IPsInUse', 'DynamicIPsAvailable'} & counters.keys():
            continue
        R.require(type(counters) is dict and {'IPsInUse', 'DynamicIPsAvailable'} <= counters.keys(),
                  'Exact native IP usage counters required')
        used, available = counters['IPsInUse'], counters['DynamicIPsAvailable']
        R.require(type(used) is int and type(available) is int and used >= 0 and available >= 0,
                  'Native IP usage counters must be nonnegative integers')
        try:
            allocation = ipaddress.ip_network(subnet, strict=True)
        except (TypeError, ValueError):
            raise R.MaintenanceError('Invalid native status subnet') from None
        R.require(used + available == allocation.num_addresses, 'Native IP counters do not reconcile')
        del counters['IPsInUse'], counters['DynamicIPsAvailable']
    return result


def validate_context(context, declared):
    R.require(type(context) is dict and set(context) == {'kind', 'engine', 'apparmor_default', 'networks'}
              and context['kind'] == 'operator-reviewed-root-app-first-start-defaults',
              'Explicit reviewed native initialization context required')
    engine = context['engine']
    R.require(type(engine) is dict and set(engine) == ENGINE_FIELDS, 'Exact Engine default fields required')
    root = engine['DockerRootDir']
    R.require(type(root) is str and root.startswith('/') and root != '/'
              and str(PurePosixPath(root)) == root and '..' not in PurePosixPath(root).parts,
              'Canonical daemon data root required')
    security = security_options(engine['SecurityOptions'])
    apparmor = security.get('apparmor', {})
    R.require(apparmor.get('name') == 'apparmor' and set(apparmor) <= {'name', 'profile'}
              and apparmor.get('profile', 'default') == 'default'
              and context['apparmor_default'] == 'docker-default' and engine['LoggingDriver'] == 'json-file',
              'Only reviewed native AppArmor and json-file defaults admitted')
    networks = context['networks']
    definitions = declared['networks']
    names = {value.get('name', 'ops-board_' + key): (key, value) for key, value in definitions.items()}
    R.require(type(networks) is dict and set(networks) == set(names) and len(names) == len(definitions),
              'Exact source-owned network context required')
    ids = set()
    for name, value in networks.items():
        network_static(value, require_usage=False)  # Captured contexts may already be normalized.
        key, source = names[name]
        R.require(type(value) is dict and 'Containers' not in value and value['Name'] == name
                  and type(value['Id']) is str and re.fullmatch(r'[a-f0-9]{64}', value['Id'])
                  and value['Id'] not in ids and value['Driver'] == source.get('driver', 'bridge')
                  and value['Scope'] == 'local' and value['Options'] == source.get('driver_opts', {})
                  and value['Internal'] is source.get('internal', False)
                  and value['Attachable'] is source.get('attachable', False) and value['Ingress'] is False
                  and value['Labels'].get(R.PREFIX + 'project') == 'ops-board'
                  and value['Labels'].get(R.PREFIX + 'network') == key and not source.get('external'),
                  'Native network identity/defaults are not bound to authored Root source')
        ids.add(value['Id'])


def recheck_native(context):
    """Recheck actual native defaults; no creation or inference of attestations."""
    engine = docker_json('info')
    R.require(R.frozen({key: engine[key] for key in ENGINE_FIELDS}) == R.frozen(context['engine']),
              'Engine initialization defaults changed')
    rows = docker_json('network', 'inspect', *sorted(context['networks']))
    R.require(type(rows) is list and len(rows) == len(context['networks'])
              and len({row['Name'] for row in rows}) == len(rows)
              and R.frozen({row['Name']: network_static(row) for row in rows}) ==
                  R.frozen({name: network_static(row, require_usage=False) for name, row in context['networks'].items()}),
              'Owned native network initialization context changed')


def first_start(expected, observed, actual, *, role, phase, context):
    """Return selected-role expected statics with only exact named init changes."""
    result, changes = copy.deepcopy(expected), []
    if context is None:
        return result, changes
    identifier = actual['Id']
    base = context['engine']['DockerRootDir'] + '/containers/' + identifier + '/'
    generated = {key: base + suffix for key, suffix in PATH_SUFFIXES.items()}
    generated.update(LogPath=base + identifier + '-json.log', AppArmorProfile=context['apparmor_default'])
    R.require(actual['Config']['Labels'][R.PREFIX + 'service'] == role
              and actual['HostConfig']['LogConfig'] == {'Type': 'json-file', 'Config': {}}
              and not any(item.startswith('apparmor=') for item in (actual['HostConfig'].get('SecurityOpt') or [])),
              'Selected app must use the reviewed source-bound Engine security/log defaults')

    def initialize(target, current, key, value, label, uninitialized):
        R.require(key in target and key in current and R.frozen(current[key]) == R.frozen(value),
                  'Native first-start default/generated field differs')
        before = target[key]
        if R.frozen(before) != R.frozen(current[key]):
            R.require(R.frozen(before) == R.frozen(uninitialized), 'Only an uninitialized default may initialize')
            changes.append({'phase': phase, 'role': role, 'field': label,
                            'before': copy.deepcopy(before), 'after': copy.deepcopy(current[key])})
            target[key] = copy.deepcopy(current[key])

    for key, value in generated.items():
        initialize(result, observed, key, value, key, '')
    for name, details in observed['NetworkSettings']['Networks'].items():
        R.require(name in context['networks'], 'Selected app uses a foreign network')
        prior = result['NetworkSettings']['Networks'][name]
        initialize(prior, details, 'NetworkID', context['networks'][name]['Id'],
                   'NetworkSettings.Networks.' + name + '.NetworkID', '')
        dns = list(dict.fromkeys([actual['Name'].removeprefix('/'), role, identifier[:12]]))
        initialize(prior, details, 'DNSNames', dns, 'NetworkSettings.Networks.' + name + '.DNSNames', None)
    return result, changes
