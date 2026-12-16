"""One documented Compose inherited-volume default, never a mount-loss waiver."""

import copy

import root_family as R


def validate_context(value, review):
    R.require(type(value) is dict and set(value) == {'kind', 'engine_id', 'security_options',
        'compose_version', 'stage_id', 'target', 'old_mode', 'new_mode'},
        'Exact inherited mount initialization context required')
    R.require(value['kind'] == 'reviewed-inherited-volume-mode-default'
        and value['stage_id'] == review['stage_id'] == '5-storage'
        and value['compose_version'] == review['creation_provenance']['compose_version'] == '5.6.0'
        and value['target'] == '/data' and value['old_mode'] == '' and value['new_mode'] == 'z'
        and type(value['engine_id']) is str and value['engine_id']
        and type(value['security_options']) is list and value['security_options']
        and all(type(v) is str and v for v in value['security_options'])
        and not any(v.startswith('name=selinux') for v in value['security_options']),
        'Inherited mode default requires the reviewed Compose/engine with SELinux disabled')
    return copy.deepcopy(value)


def match(actual, previous, service, old_image, new_image, context):
    observed = R.mounts(actual)
    expected = copy.deepcopy(previous['mounts'])
    changes = []
    if observed != expected and context is not None:
        target = context['target']
        before, after = expected.get(target), observed.get(target)
        R.require(actual['Config']['Labels'][R.PREFIX + 'service'] == 'plane-minio'
            and before is not None and after is not None and before['Mode'] == context['old_mode']
            and after['Mode'] == context['new_mode'] and before['Type'] == 'volume'
            and before['RW'] is True and before.get('Driver') == 'local' and before.get('Propagation') == ''
            and target not in {m['target'] for m in service.get('volumes', [])}
            and target in (old_image['Config'].get('Volumes') or {})
            and target in (new_image['Config'].get('Volumes') or {}),
            'Observed mode change is not the exact inherited storage default')
        expected[target]['Mode'] = context['new_mode']
        changes.append({'target': target, 'old_mode': context['old_mode'], 'new_mode': context['new_mode']})
    R.require(R.frozen(observed) == R.frozen(expected),
              'Root actual physical mounts, access and options must be preserved')
    return changes


def host(previous, actual, context):
    """Compose makes the same retained image volume explicit in HostConfig."""
    expected = copy.deepcopy(previous['host'])
    if context is not None and expected.get('Mounts') in (None, []):
        target = context['target']
        mount = previous['mounts'].get(target)
        if mount is not None:
            retained = [{'Type': 'volume', 'Source': mount['Name'], 'Target': target}]
            if actual['HostConfig'].get('Mounts') == retained:
                R.require(actual['Config']['Labels'][R.PREFIX + 'service'] == 'plane-minio'
                    and R.mounts(actual)[target]['Mode'] == context['new_mode'],
                    'Retained HostConfig mount is not the reviewed storage initialization')
                expected['Mounts'] = retained
    return expected
