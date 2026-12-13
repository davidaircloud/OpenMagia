"""Provider-neutral chat connection; credentials stay outside the served app tree."""
import json
import os
from pathlib import Path
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from types import SimpleNamespace


def config_path():
    override=os.environ.get('OPENMAGIA_SETTINGS_DIR')
    folder=Path(override) if override else (Path.home()/'Library'/'Application Support'/'OpenMagia' if sys.platform=='darwin' else Path(os.environ.get('APPDATA',str(Path.home()/'.config')))/'OpenMagia')
    return folder/'magia-connection.json'


def read():
    try:
        value=json.loads(config_path().read_text())
        if isinstance(value,dict):return value
    except (OSError,ValueError):pass
    return {'mode':'builtin','endpoint':'','model':''}


def public(value=None):
    value=read() if value is None else value
    return {key:value.get(key,'') for key in ('mode','endpoint','model')}|{'has_key':bool(value.get('api_key'))}


def validate(body,previous=None):
    previous=previous or read();mode=body.get('mode','builtin')
    if mode not in ('builtin','endpoint'):raise ValueError('Choose the existing model or a model endpoint')
    endpoint=str(body.get('endpoint',previous.get('endpoint',''))).strip().rstrip('/')
    model=str(body.get('model',previous.get('model',''))).strip()
    parsed=urllib.parse.urlparse(endpoint)
    if mode=='endpoint':
        if parsed.scheme not in ('http','https') or not parsed.hostname:raise ValueError('Enter a valid model base URL')
        if parsed.scheme=='http' and parsed.hostname not in ('localhost','127.0.0.1','::1'):raise ValueError('Use HTTPS for a model outside this computer')
        if parsed.username or parsed.password or parsed.query or parsed.fragment:raise ValueError('Put the API key in its own field, not the URL')
        if not model or len(model)>200:raise ValueError('Enter the model ID from your provider')
        if endpoint.endswith('/chat/completions'):endpoint=endpoint[:-len('/chat/completions')]
    key='' if body.get('clear_key') else str(body.get('api_key') or previous.get('api_key') or '')
    # Changing providers never reuses a saved key with a different server.
    if previous.get('endpoint') and endpoint!=previous['endpoint'] and not body.get('api_key'):key=''
    if len(key)>8192 or '\n' in key or '\r' in key:raise ValueError('Invalid API key')
    return {'mode':mode,'endpoint':endpoint,'model':model,'api_key':key}


def save(body):
    value=validate(body);path=config_path();path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    descriptor,temporary=tempfile.mkstemp(prefix='.magia-',dir=path.parent)
    try:
        with os.fdopen(descriptor,'w') as handle:json.dump(value,handle,indent=2)
        os.chmod(temporary,0o600);os.replace(temporary,path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return public(value)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise ValueError('The model endpoint redirected. Use its final base URL in Settings.')


def complete(value,prompt,max_tokens=420,timeout=60):
    headers={'Content-Type':'application/json','Accept':'application/json'}
    if value.get('api_key'):headers['Authorization']='Bearer '+value['api_key']
    payload={'model':value['model'],'messages':[{'role':'user','content':prompt}],'max_tokens':max_tokens,'stream':False}
    request=urllib.request.Request(value['endpoint']+'/chat/completions',data=json.dumps(payload).encode(),headers=headers,method='POST')
    try:
        with urllib.request.build_opener(NoRedirect).open(request,timeout=timeout) as response:
            raw=response.read(2*1024*1024+1)
            if len(raw)>2*1024*1024:raise ValueError('The model response is too large')
            result=json.loads(raw)
    except urllib.error.HTTPError as error:raise ValueError('The model endpoint returned HTTP '+str(error.code)+'. Check its URL, model ID and API key.') from None
    except urllib.error.URLError as error:raise ValueError('Could not reach the model endpoint. Check that it is running and the base URL is correct.') from None
    try:
        message=result['choices'][0]['message'];content=message.get('content')
        if isinstance(content,list):content=''.join(part.get('text','') for part in content if isinstance(part,dict))
        if not isinstance(content,str) or not content.strip():raise ValueError('empty')
        return content
    except (KeyError,IndexError,TypeError,ValueError):raise ValueError('This endpoint did not return a compatible chat response') from None


def available(app):
    value=read()
    return bool(value.get('endpoint') and value.get('model')) if value.get('mode')=='endpoint' else app.formatter_available()


def run(app,cmd,timeout=60):
    value=read()
    if value.get('mode')!='endpoint':return app.run_formatter_command(cmd,timeout=timeout)
    prompt=cmd[cmd.index('-p')+1];tokens=int(cmd[cmd.index('-n')+1]) if '-n' in cmd else 420
    return SimpleNamespace(stdout=complete(value,prompt,tokens,timeout),stderr='',returncode=0)
