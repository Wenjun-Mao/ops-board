"""Full native bucket/object/config readback; transport metadata is not object state."""

from common import MaintenanceError, write_json
from storage_policy import client


AUDIT = r'''import signal;signal.alarm(105)
import os,sys,json,boto3,hashlib
from botocore.exceptions import ClientError
os.environ.update(json.loads(sys.stdin.read()))
# Empty region is accepted by the shipped presigner but not SDK endpoint discovery.
s=boto3.client('s3',endpoint_url=os.environ['AWS_S3_ENDPOINT_URL'],aws_access_key_id=os.environ['AWS_ACCESS_KEY_ID'],aws_secret_access_key=os.environ['AWS_SECRET_ACCESS_KEY'],region_name=os.environ.get('AWS_REGION') or None,config=boto3.session.Config(signature_version='s3v4'))
def get(method,absent,**params):
 try:response=getattr(s,method)(**params)
 except ClientError as e:
  if e.response['Error']['Code'] in absent:return None
  raise
 return {k:v for k,v in response.items() if k!='ResponseMetadata'}
result=[]
for bucket in s.list_buckets()['Buckets']:
 name=bucket['Name'];options={}
 for key,method,absent in [
  ('versioning','get_bucket_versioning',[]),('policy','get_bucket_policy',['NoSuchBucketPolicy']),
  ('cors','get_bucket_cors',['NoSuchCORSConfiguration']),('lifecycle','get_bucket_lifecycle_configuration',['NoSuchLifecycleConfiguration']),
  ('encryption','get_bucket_encryption',['ServerSideEncryptionConfigurationNotFoundError']),
  ('lock','get_object_lock_configuration',['ObjectLockConfigurationNotFoundError'])]:
  options[key]=get(method,absent,Bucket=name)
 if options['policy'] is not None:options['policy']['Policy']=json.loads(options['policy']['Policy'])
 objects=[]
 for page in s.get_paginator('list_objects_v2').paginate(Bucket=name):
  for item in page.get('Contents',[]):
   key=item['Key'];head=get('head_object',[],Bucket=name,Key=key)
   response=s.get_object(Bucket=name,Key=key);digest=hashlib.sha256();length=0
   with response['Body'] as body:
    for part in iter(lambda:body.read(1024*1024),b''):digest.update(part);length+=len(part)
   assert length==head['ContentLength']
   tags=get('get_object_tagging',[],Bucket=name,Key=key)
   objects.append({'key':key,'bytes':length,'sha256':digest.hexdigest(),'head':head,'tags':tags})
 multipart=[]
 for page in s.get_paginator('list_multipart_uploads').paginate(Bucket=name):multipart.extend(page.get('Uploads',[]))
 versions=[];markers=[]
 for page in s.get_paginator('list_object_versions').paginate(Bucket=name):
  versions.extend(page.get('Versions',[]));markers.extend(page.get('DeleteMarkers',[]))
 result.append({'bucket':bucket,'configuration':options,'objects':sorted(objects,key=lambda o:o['key']),
                'multipart':multipart,'versions':versions,'delete_markers':markers})
print(json.dumps({'buckets':sorted(result,key=lambda b:b['bucket']['Name']),
 'configured_region':os.environ.get('AWS_REGION'),'discovery_region':s.meta.region_name},default=str))
'''


def inventory(family, label):
    if not label.isascii() or not label.replace('-', '').isalnum():
        raise MaintenanceError('Storage inventory requires a safe evidence basename')
    result = client(family, AUDIT)
    write_json(family.folder / (label + '-storage.json'), result)
    return result


def match(before, after):
    if before != after:
        raise MaintenanceError('Native storage state changed; inspect exact object/config/version differences')
    return {'all_bucket_object_metadata_bytes_exact': True,
            'objects': sum(len(b['objects']) for b in before['buckets'])}
