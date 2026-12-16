"""Native persisted editor/cache measurements, separate from browser appearances."""

import time

from common import MaintenanceError, write_json

PAGE = r'''import json,hashlib
from html.parser import HTMLParser
from plane.db.models import Page,Issue
class Text(HTMLParser):
 def __init__(self):super().__init__();self.parts=[]
 def handle_data(self,data):self.parts.append(data)
p=Page.objects.get(pk=PAGE_ID)
h=Text();h.feed(p.description_html)
print(json.dumps({'id':str(p.id),'name':p.name,'text':''.join(h.parts),'html_sha256':hashlib.sha256(p.description_html.encode()).hexdigest(),
 'binary_bytes':len(p.description_binary or b''),'binary_sha256':hashlib.sha256(bytes(p.description_binary or b'')).hexdigest(),
 'issue':Issue.objects.filter(pk=ISSUE_ID).values('id','name').first()},default=str))
'''

CACHE = r'''import json,importlib
from django.core.cache import cache
from django.conf import settings
value={'actor':ACTOR,'purpose':'fresh Django cache readback','payload':'caf\u00e9 \u4e2d\u6587'}
cache.set(CACHE_KEY,value,timeout=1200)
if cache.get(CACHE_KEY)!=value:raise RuntimeError('Fresh cache write/read failed')
SessionStore=importlib.import_module(settings.SESSION_ENGINE).SessionStore
model=SessionStore().get_model_class()
print(json.dumps({'cache_read_write_exact':True,'backend':settings.CACHES['default']['BACKEND'],
 'session_engine':settings.SESSION_ENGINE,'session_table':model._meta.db_table,'session_rows':model.objects.count(),
 'csrf_origins':settings.CSRF_TRUSTED_ORIGINS,'html_mime_allowlisted':'text/html' in settings.ATTACHMENT_MIME_TYPES,
 'msdownload_mime_allowlisted':'application/x-msdownload' in settings.ATTACHMENT_MIME_TYPES}))
'''


def verify(family, *, page_id, page_name, text, issue_id, issue_name, label):
    if not label.isascii() or not label.replace('-', '').isalnum():
        raise MaintenanceError('Document proof label must be a safe ASCII basename')
    script = PAGE.replace('PAGE_ID', repr(page_id)).replace('ISSUE_ID', repr(issue_id))
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        value = family.shell(script)
        if time.monotonic() >= deadline:
            write_json(family.folder / (label + '-document-refusal.json'), value)
            raise MaintenanceError('Normal editor text was not natively persisted within its bound')
        if value['text'] == text:
            break
        time.sleep(2)
    else:
        write_json(family.folder / (label + '-document-refusal.json'), value)
        raise MaintenanceError('Normal editor text was not natively persisted within its bound')
    if (value['id'] != page_id or value['name'] != page_name or value['binary_bytes'] <= 0 or
            value['issue'] != {'id': issue_id, 'name': issue_name}):
        raise MaintenanceError('Native page binary/identity or work-item edit differs')
    write_json(family.folder / (label + '-document.json'), value)
    family.check_outside()
    return value


def fresh_cache(family):
    script = CACHE.replace('ACTOR', repr(family.actor)).replace('CACHE_KEY', repr('ops-board:app142:cache:' + family.actor))
    value = family.shell(script)
    write_json(family.folder / 'fresh-django-cache.json', value)
    family.check_outside()
    return value
