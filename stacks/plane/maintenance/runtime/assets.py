"""Read genuine uploaded assets, object bytes and denied anonymous access."""

from common import MaintenanceError, write_json
from application import APP_READ

DETAILS = r'''import json
from plane.db.models import FileAsset,IssueActivity
assets=list(FileAsset._base_manager.values('id','asset','attributes','is_uploaded','storage_metadata','created_by','issue_id'))
activities=list(IssueActivity._base_manager.filter(field='attachment').values('issue_id','new_value'))
print(json.dumps({'assets':assets,'attachment_activities':activities},default=str))
'''

DENIAL = r'''import json,os,urllib.request,urllib.error
from urllib.parse import quote
from plane.db.models import FileAsset
a=FileAsset.objects.get(pk=ASSET_ID)
path='/api/assets/v2/workspaces/'+a.workspace.slug+'/projects/'+str(a.project_id)+'/issues/'+str(a.issue_id)+'/attachments/'
def status(request):
 try:
  with urllib.request.urlopen(request,timeout=10) as response:return response.status
 except urllib.error.HTTPError as error:return error.code
print(json.dumps({'anonymous_api_post':status(urllib.request.Request('http://proxy'+path,data=json.dumps({'name':'anonymous.txt','type':'','size':1}).encode(),headers={'Content-Type':'application/json'})),
 'unsigned_object_get':status(os.environ['AWS_S3_ENDPOINT_URL'].rstrip('/')+'/'+quote(os.environ['AWS_S3_BUCKET_NAME'])+'/'+quote(a.asset.name,safe='/')),
 'unsigned_proxy_get':status('http://proxy/'+quote(os.environ['AWS_S3_BUCKET_NAME'])+'/'+quote(a.asset.name,safe='/'))}))
'''


def inventory(family, *, label):
    if not label.isascii() or not label.replace('-', '').isalnum():
        raise MaintenanceError('Asset evidence label must be a safe ASCII basename')
    objects = family.shell(APP_READ)
    details = family.shell(DETAILS)
    result = objects | details
    write_json(family.folder / (label + '-assets.json'), result)
    family.check_outside()
    return result


def uploaded(value, *, asset_id, name, mime, size, sha256, owner_id):
    matches = [a for a in value['assets'] if a['id'] == asset_id]
    if len(matches) != 1:
        raise MaintenanceError('Uploaded asset identity is missing/duplicated')
    asset = matches[0]
    if asset['is_uploaded'] is not True or asset['created_by'] != owner_id:
        raise MaintenanceError('Uploaded asset completion or owner changed')
    if asset['attributes'] != {'name': name, 'type': mime, 'size': size}:
        raise MaintenanceError('Browser upload attributes differ from the proved contract')
    objects = [o for o in value['objects'] if o['key'] == asset['asset']]
    if len(objects) != 1 or objects[0] != {'key': asset['asset'], 'bytes': size, 'sha256': sha256, 'content_type': mime}:
        raise MaintenanceError('Uploaded object hash, length or MIME differs')
    metadata = asset['storage_metadata']
    if not metadata or metadata.get('ContentType') != mime or metadata.get('ContentLength') != size:
        raise MaintenanceError('Real background object-metadata task has not persisted its result')
    return {'asset_id': asset_id, 'native_owner_exact': True, 'bytes_hash_mime_exact': True,
            'real_metadata_task_side_effect': True}


def preserve_objects(before, after):
    old = {o['key']: o for o in before['objects']}
    new = {o['key']: o for o in after['objects']}
    if len(old) != len(before['objects']) or len(new) != len(after['objects']) or any(new.get(k) != v for k, v in old.items()):
        raise MaintenanceError('Prior object bytes or content metadata changed/disappeared')
    return {'prior_objects_preserved': len(old)}


def deny_anonymous(family, asset_id):
    script = DENIAL.replace('ASSET_ID', repr(asset_id))
    result = family.shell(script)
    write_json(family.folder / 'anonymous-asset-denial.json', result)
    if result['anonymous_api_post'] not in {401, 403} or any(result[k] != 403 for k in ['unsigned_object_get', 'unsigned_proxy_get']):
        raise MaintenanceError('Anonymous API/storage access was not denied as required')
    family.check_outside()
    return result
