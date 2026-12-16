"""Pure acceptance for this deployment's explicitly audited storage features.

Versioned/encrypted objects, custom IAM and external identity need a separate
migration audit; they cannot pass by comparing a partial current-object listing.
"""

import copy

from root_family import frozen, require

OLD_POLICIES = {'consoleAdmin', 'diagnostics', 'readonly', 'readwrite', 'writeonly'}
SILO_POLICIES = OLD_POLICIES | {'tablesAdmin', 'tablesReadWrite', 'consolereadonly',
                              'iamAdmin', 'tablesReadOnly', 'infraAdmin'}


def policy_body(record):
    """Only Action/Resource sets are unordered; raw native evidence is retained."""
    result = copy.deepcopy(record)
    try:
        info = result['policyInfo']
        require(info['PolicyName'] == result['policy'] and type(info['Policy']) is dict,
                'Policy details do not bind the named native policy')
        statements = info['Policy']['Statement']
        require(type(statements) is list and statements, 'Policy statements are missing')
        for statement in statements:
            require(type(statement) is dict and 'Action' in statement, 'Unsupported policy statement')
            for key in ['Action', 'Resource']:
                if key not in statement:
                    continue
                values = statement[key]
                require(type(values) is list and all(type(v) is str and v for v in values)
                        and len(values) == len(set(values)) and (values or key == 'Resource'),
                        'Policy action/resource set is malformed or duplicated')
                statement[key] = sorted(values)
        return result
    except (KeyError, TypeError):
        from common import MaintenanceError
        raise MaintenanceError('Malformed native policy body') from None


def match_policy_bodies(before, after, names, *, silo_builtin_extension=False):
    extensions = []
    for name in names:
        require(name in before and name in after, 'Existing policy body is missing')
        old, new = policy_body(before[name]), policy_body(after[name])
        if silo_builtin_extension and name == 'consoleAdmin' and old != new:
            policy = new['policyInfo']['Policy']
            require(len(policy['Statement']) == len(old['policyInfo']['Policy']['Statement']) + 1
                and policy['Statement'][-1] == {'Effect': 'Allow', 'Action': ['s3tables:*'],
                    'Resource': ['arn:aws:s3tables:::*']},
                'Silo consoleAdmin difference is not its exact shipped S3 Tables addition')
            policy['Statement'].pop()
            extensions.append({'policy': name, 'unused_builtin_s3tables_statement_added': True})
        require(frozen(old) == frozen(new), 'Existing policy body changed')
    return {'policy_action_resource_membership_and_all_other_fields_exact': True,
            'vendor_builtin_extensions': extensions}


def supported(inventory, iam, *, engine):
    require(engine in {'minio', 'silo'}, 'Unknown storage preservation engine')
    require(not iam['users'] and iam['groups'] == [{'status': 'success'}]
            and iam['root_service_accounts'] == [],
            'Custom IAM users/groups/service accounts need an explicit complete audit')
    expected = OLD_POLICIES if engine == 'minio' else SILO_POLICIES
    names = [row['policy'] for row in iam['policies']]
    require(len(names) == len(set(names)) and set(names) == expected
            and set(iam['policy_bodies']) == expected,
            'Custom or missing storage policies are outside the reviewed migration')
    for name, value in iam['policy_bodies'].items():
        require(value.get('status') == 'success' and value.get('policy') == name
                and value.get('isGroup') is False and type(value.get('policyInfo')) is dict,
                'Policy body or principal classification is missing')
        policy_body(value)
    require(not any(name.startswith(('identity_', 'kms', 'notify_')) for name in iam['active_configuration']),
            'External identity, encryption or notifications require separate migration proof')
    require(len(inventory['buckets']) == 1, 'This storage migration requires its one audited application bucket')
    for bucket in inventory['buckets']:
        settings = bucket['configuration']
        require(settings['versioning'] == {} and all(settings[key] is None
            for key in ['policy', 'cors', 'lifecycle', 'encryption', 'lock']),
            'Active bucket policy/versioning/lifecycle/encryption/lock requires separate proof')
        require(not bucket['multipart'] and not bucket['delete_markers'],
                'Multipart uploads or deletion history require complete historical proof')
        objects = {row['key']: row for row in bucket['objects']}
        require(len(objects) == len(bucket['objects']), 'Duplicated current object identity')
        seen = set()
        for version in bucket['versions']:
            require(version['Key'] in objects and version['Key'] not in seen
                    and version.get('VersionId') == 'null' and version.get('IsLatest') is True,
                    'Historical/noncurrent versions need complete version-byte proof')
            seen.add(version['Key'])
        require(seen == set(objects), 'Current object/version inventory differs')
        for row in objects.values():
            require(not any(key in row['head'] for key in
                ['ServerSideEncryption', 'SSEKMSKeyId', 'SSECustomerAlgorithm']),
                'Encrypted object requires external-key and complete encryption proof')
    return {'audited_feature_scope_supported': True, 'custom_principals': 0,
            'objects': sum(len(b['objects']) for b in inventory['buckets'])}


def preserved(before, after, old_iam, new_iam, *, replacement=False):
    supported(before, old_iam, engine='minio' if replacement else 'silo')
    supported(after, new_iam, engine='silo')
    require(frozen(before) == frozen(after), 'Storage bucket/object/config/version bytes or metadata changed')
    require(frozen(old_iam['active_configuration']) == frozen(new_iam['active_configuration']),
            'Active storage configuration changed')
    shared = OLD_POLICIES if replacement else SILO_POLICIES
    policies = match_policy_bodies(old_iam['policy_bodies'], new_iam['policy_bodies'], shared,
                                  silo_builtin_extension=replacement)
    old_lists = {r['policy']: r for r in old_iam['policies']}
    new_lists = {r['policy']: r for r in new_iam['policies']}
    require(all(frozen(old_lists[n]) == frozen(new_lists[n]) for n in shared),
            'Existing policy listing fields changed')
    return {'current_objects_and_metadata_exact': True, 'active_configuration_exact': True,
            'existing_policy_bodies_exact': not policies['vendor_builtin_extensions'],
            'existing_policy_bodies_preserved_with_named_unused_vendor_extension': policies,
            'no_new_principal_or_grant': True,
            'additional_builtin_policies': sorted(SILO_POLICIES - OLD_POLICIES) if replacement else []}
