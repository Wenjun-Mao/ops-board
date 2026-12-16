"""Exact source-derived Compose no-deps creation label, not label tolerance."""

from common import MaintenanceError


def validate_label(label, service, selected):
    """Compose selects services before serializing the unordered dependency map."""
    if type(label) is not str or type(selected) not in {list, tuple, set, frozenset}:
        raise MaintenanceError('Typed selected-service dependency label required')
    dependencies = service.get('depends_on', {})
    if type(dependencies) is not dict or len(set(selected)) != len(selected):
        raise MaintenanceError('Exact resolved dependency graph required')
    expected = {}
    for name, value in dependencies.items():
        if type(name) is not str or not name or ':' in name or ',' in name or type(value) is not dict:
            raise MaintenanceError('Malformed resolved creation dependency')
        condition, restart = value.get('condition'), value.get('restart', False)
        if condition not in {'service_started', 'service_healthy', 'service_completed_successfully'} or type(restart) is not bool:
            raise MaintenanceError('Typed dependency condition/restart required')
        if name in selected:
            expected[name] = (condition, restart)
    actual = {}
    for item in label.split(',') if label else []:
        fields = item.split(':')
        if len(fields) != 3 or not fields[0] or fields[0] in actual or fields[2] not in {'true', 'false'}:
            raise MaintenanceError('Malformed or duplicated native dependency label')
        actual[fields[0]] = (fields[1], fields[2] == 'true')
    if actual != expected:
        raise MaintenanceError('Native dependency label differs from selected source graph')
    return label
