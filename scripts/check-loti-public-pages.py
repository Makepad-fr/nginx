#!/usr/bin/env python3
"""Read-only checks of Loti's public support pages, redirects and original site."""
import json
import urllib.error
import urllib.request

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None
opener = urllib.request.build_opener(NoRedirect())

def fetch(url, accept='text/html'):
    request = urllib.request.Request(url, headers={'Accept':accept})
    try:
        response = opener.open(request,timeout=15)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        return response.status,dict(response.headers),response.read()

results=[]
for path in ['/assistance','/confidentialite']:
    status,headers,body=fetch('https://loti.makepad.fr'+path)
    assert status==200 and b'Loti' in body and b'AlerteConso' not in body,(path,status)
    assert b'<script' not in body.lower(), 'Loti store pages must remain script-free'
    assert b'Loti.com' not in body and b'loti.com' not in body
    if path == '/confidentialite':
        assert body.count(b'alerteconso.com') >= 2
        assert b'Sentry' in body and b'OpenPanel' in body and b'build 5' in body, 'Loti telemetry privacy disclosure regressed'
    assert "img-src 'self'" in headers.get('Content-Security-Policy','')
    results.append({'path':path,'status':status,'brand':'Loti'})
for path in ['/loti-app-icon.png','/loti-holding-product.png','/loti-scanning.png']:
    status,headers,body=fetch('https://loti.makepad.fr'+path)
    assert status==200 and body.startswith(b'\x89PNG'),(path,status)
    results.append({'path':path,'status':status})
for scheme in ['https','http']:
    for path in ['/','/recalls?search=test%20value&page=2','/api/ios/telemetry','/unknown','/assistance/']:
        status,headers,body=fetch(scheme+'://loti.makepad.fr'+path)
        location=headers.get('Location')
        assert status==308 and location=='https://alerteconso.com'+path,(scheme,path,status,location)
        results.append({'url':scheme+'://loti.makepad.fr'+path,'status':status,'location':location})
for path in ['/','/assistance','/confidentialite']:
    status,headers,body=fetch('https://alerteconso.com'+path)
    assert status==200 and b'AlerteConso' in body,(path,status)
    if path == '/confidentialite':
        assert b'Sentry' in body and b'OpenPanel' in body and b'build 5' in body, 'Original privacy disclosure regressed'
    results.append({'original':path,'status':status,'brand':'AlerteConso'})
status,headers,body=fetch('https://alerteconso.com/recalls?limit=1','application/json')
assert status==200
json.loads(body)
results.append({'original':'/recalls?limit=1','status':status,'json':True})
print(json.dumps({'passed':len(results),'checks':results},indent=2))
