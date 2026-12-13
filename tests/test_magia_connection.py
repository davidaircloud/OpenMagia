import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import patch
import magia_connection as connection
import agent_connections
import openmagia_mcp


class Connections(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.env=patch.dict(os.environ,{'OPENMAGIA_SETTINGS_DIR':self.temp.name});self.env.start()
    def tearDown(self):self.env.stop();self.temp.cleanup()

    def test_credentials_are_private_and_never_returned_to_the_browser(self):
        public=connection.save({'mode':'endpoint','endpoint':'https://provider.example/v1','model':'independent-model','api_key':'fixture-only-key'})
        self.assertTrue(public['has_key']);self.assertNotIn('api_key',public);self.assertNotIn('fixture-only-key',json.dumps(public))
        self.assertEqual(connection.config_path().stat().st_mode&0o777,0o600)
        same=connection.validate({'mode':'endpoint','endpoint':'https://provider.example/v1','model':'another-model','api_key':''})
        self.assertEqual(same['api_key'],'fixture-only-key')
        other=connection.validate({'mode':'endpoint','endpoint':'https://other.example/v1','model':'model','api_key':''})
        self.assertEqual(other['api_key'],'')
        self.assertEqual(connection.validate({'mode':'builtin','clear_key':True})['api_key'],'')

    def test_remote_transport_and_model_validation(self):
        for body in ({'endpoint':'http://remote.example/v1','model':'m'},{'endpoint':'https://secret@provider.example/v1','model':'m'},{'endpoint':'https://provider.example/v1?key=bad','model':'m'},{'endpoint':'https://provider.example/v1','model':''}):
            with self.assertRaises(ValueError):connection.validate({'mode':'endpoint',**body})
        result=connection.validate({'mode':'endpoint','endpoint':'http://127.0.0.1:1234/v1/chat/completions','model':'any-model'})
        self.assertEqual(result['endpoint'],'http://127.0.0.1:1234/v1')

    def test_redirects_are_not_followed_with_credentials(self):
        with self.assertRaises(ValueError):connection.NoRedirect().redirect_request(None,None,None,None,None,None)

    def test_real_provider_neutral_request_and_authentication(self):
        observed=[]
        class Provider(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                payload=json.loads(self.rfile.read(int(self.headers['Content-Length'])));observed.append((self.path,self.headers.get('Authorization'),payload))
                raw=json.dumps({'choices':[{'message':{'content':'{"intent":"help","options":[],"reply":"I can help edit your video."}'}}]}).encode()
                self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
        server=ThreadingHTTPServer(('127.0.0.1',0),Provider);threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            config={'mode':'endpoint','endpoint':f'http://127.0.0.1:{server.server_port}/v1','model':'not-an-openai-model','api_key':'fixture-only-key'}
            connection.save(config)
            app=SimpleNamespace(formatter_available=lambda:False)
            self.assertTrue(connection.available(app))
            result=connection.run(app,['local','-p','Describe available edits','-n','100'])
            self.assertIn('edit your video',result.stdout)
            path,authorization,payload=observed[0];self.assertEqual(path,'/v1/chat/completions');self.assertEqual(authorization,'Bearer fixture-only-key');self.assertEqual(payload['model'],'not-an-openai-model')
            self.assertFalse(payload['stream'])
        finally:server.shutdown();server.server_close()

    def test_mcp_configuration_is_generated_for_this_installation(self):
        root=Path(__file__).resolve().parents[1]
        result=agent_connections.setup(SimpleNamespace(ROOT=root,PORT=18730))
        entry=result['configuration']['mcpServers']['openmagia']
        self.assertEqual(entry['args'],[str(root/'openmagia_mcp.py')]);self.assertIn('18730',entry['env']['OPENMAGIA_URL']);self.assertIn('codex mcp add openmagia',result['codex_command']);self.assertIn('[mcp_servers.openmagia]',result['codex_toml'])
        self.assertIn('get_editing_guide',result['tools']);self.assertIn('ask_magia',result['tools']);self.assertIn('apply_magia_suggestion',result['tools']);self.assertIn('user to confirm',result['agent_instructions'])

if __name__=='__main__':unittest.main()
