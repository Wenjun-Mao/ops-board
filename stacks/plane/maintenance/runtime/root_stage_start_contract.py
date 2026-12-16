"""Pure admission of one infrastructure target's genuine initial start."""

import copy
from datetime import datetime, timezone

import root_family as R
from family import INFRA
from root_inherited_mounts import creation_declaration


def effective_declaration(review):
    """Retain authored mount syntax; add only previously inherited mounts."""
    declared = copy.deepcopy(review['declared'])
    creation = review['creation_sources']
    for role in review['target_services']:
        service = declared['services'][role]
        secret_targets = {}
        for secret in service.get('secrets', []):
            secret = {'source': secret} if isinstance(secret, str) else secret
            target = secret.get('target', secret['source'])
            target = target if target.startswith('/') else '/run/secrets/' + target
            secret_targets[target] = declared['secrets'][secret['source']]['file']
        mounts = service.setdefault('volumes', [])
        targets = {m['target'] for m in mounts}
        R.require(len(targets) == len(mounts), 'Duplicated authored mount target')
        for mount in creation['services'][role].get('volumes', []):
            if mount['target'] in targets:
                continue
            if mount['target'] in secret_targets:
                R.require(mount['type'] == 'bind' and mount.get('read_only') is True
                          and mount['source'] == secret_targets[mount['target']],
                          'Generated secret bind differs from authored secret authority')
                continue
            R.require(mount['type'] == 'volume', 'Inherited creation mount must be a retained volume')
            key = mount['source']
            definition = creation['volumes'][key]
            R.require(key not in declared['volumes'] or declared['volumes'][key] == definition,
                      'Inherited creation volume alias differs')
            declared['volumes'][key] = copy.deepcopy(definition)
            mounts.append(copy.deepcopy(mount))
            targets.add(mount['target'])
    return R.scope(declared)


def admit(data, prestart, containers):
    review, old = data['review'], data['old']
    targets = set(review['target_services'])
    R.require(targets <= set(INFRA) and len(targets) == 1,
              'Initial infrastructure start cannot admit a new application/schema cohort')
    R.require(prestart.get('kind') == 'reviewed-root-prestart' and prestart.get('stage_id') == review['stage_id'],
              'Initial start requires this exact reviewed pre-start stage')
    expected = copy.deepcopy(prestart['capture'])
    R.require(expected['declared'] == review['declared'] and expected['config_files'] == review['config_files']
              and expected['role_config_files'] == review['role_config_files'], 'Pre-start source/provenance differs')
    values = R.owned(containers, review['role_config_files'])
    # Source remains authored; the pure proof binds omitted image volumes to
    # frozen physical aliases without promoting those aliases into source.
    creation = creation_declaration(data)
    actual = R.capture_contracts(containers, creation, data['metadata'],
                                config_files=review['config_files'], role_config_files=review['role_config_files'])
    R.require(set(prestart['recreations']) == targets, 'Pre-start recreation scope differs')
    transitions = []
    for role, container in values.items():
        state = container['State']
        if role not in targets:
            R.require(R.clean_exit(state) and expected['contracts'][role] == old['contracts'][role],
                      'Untouched role or actual job must remain held exactly')
            continue
        replacement = prestart['recreations'][role]
        R.require(replacement == {'old_id': old['contracts'][role]['id'], 'new_id': container['Id']}
                  and expected['contracts'][role]['id'] == container['Id'], 'Started target identity differs')
        created = prestart['created_states'][role]
        R.require(created['Status'] == 'created' and created['Running'] is False and created['Pid'] == 0,
                  'Initial start lacks its never-started source state')
        R.require(state['Status'] == 'running' and state['Running'] is True and state['OOMKilled'] is False
                  and state['Paused'] is False and state['Restarting'] is False and state['Dead'] is False
                  and type(state['Pid']) is int and state['Pid'] > 0 and state['Error'] == '',
                  'Initial target start must be genuinely running without OOM or failed state')
        R.require(type(container['RestartCount']) is int and container['RestartCount'] == 0
                  and type(state['ExitCode']) is int and state['ExitCode'] == 0,
                  'Initial target start cannot hide a retry or failed exit')
        started = datetime.fromisoformat(state['StartedAt'].replace('Z', '+00:00'))
        R.require(started.tzinfo is not None and started > datetime(1970, 1, 1, tzinfo=timezone.utc),
                  'Initial target start timestamp is not genuine')
        before = expected['contracts'][role]['host']
        after = actual['contracts'][role]['host']
        previous = before.get('OomKillDisable', 'missing')
        current = after.get('OomKillDisable', 'missing')
        if (previous is None and current is False) or (previous is False and current is None):
            before['OomKillDisable'] = current
            transitions.append({'role': role, 'field': 'OomKillDisable', 'before': previous, 'after': current})
    R.require(R.frozen(expected) == R.frozen(actual),
              'Initial start changed a contract beyond the named OOM-default representation')
    return {'kind': 'reviewed-root-infrastructure-start', 'stage_id': review['stage_id'],
            'capture': actual, 'default_initializations': transitions,
            'permission_to_resume_writers': False, 'native_data_catalog_proof_required': True}
