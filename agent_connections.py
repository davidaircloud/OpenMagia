"""Discoverable client setup and a real, read-only MCP self-test."""
import json
import os
import shlex
import subprocess
import sys
import openmagia_mcp

AGENT_GUIDE=('Connect the OpenMagia stdio MCP server and keep the editor running. Call get_editing_guide and get_inspector_tools, then inspect_clip or inspect_project. Prefer the named Inspector proposal tools and apply_inspector_edit so edits appear with Reset controls in Magia. '
 'Use source seconds for in/out points and words; use timeline seconds for clip starts and fades. '
 'Search media before choosing clips; never invent media IDs. Prepare propose_edit with the inspected project and revision. '
 'Explain the exact proposed changes and wait for the user to confirm before apply_edit. '
 'Use a new request_id for each edit; retry the same request_id only for the identical edit. '
 'Preserve existing nested color/input LUT settings when changing a grade. Reinspect and prepare a new proposal if the revision changes. Original media is not modified; timeline Undo is available. '
 'You can also use ask_magia and apply_magia_suggestion to create changes with reset controls in Magia. '
 'For motion graphics, call list_motion_templates, then propose_motion_film, and apply it with apply_inspector_edit after the user confirms. A storyboard can use Huashu Motion too: draft_storyboard with engine huashu-motion, approve the scene text, then produce. '
 'For an educational or explainer video with a talking presenter, read_skill avatar-explainer, write the plan with propose_explainer, then repeat propose_next_explainer_step until it says done. '
 'To start a new project, call create_project (confirm with the user first); import_media brings screenshots and other files into Media. A stale suggestion is refreshed automatically on apply when it still does the same thing; otherwise use refresh_magia_suggestion, and dismiss_magia_suggestion for ones you will not use.')


def setup(app):
    entry={'command':sys.executable,'args':[str(app.ROOT/'openmagia_mcp.py')],'env':{'OPENMAGIA_URL':f'http://127.0.0.1:{app.PORT}'}}
    toml='[mcp_servers.openmagia]\ncommand = '+json.dumps(entry['command'])+'\nargs = '+json.dumps(entry['args'])+'\n\n[mcp_servers.openmagia.env]\nOPENMAGIA_URL = '+json.dumps(entry['env']['OPENMAGIA_URL'])+'\n'
    return {'configuration':{'mcpServers':{'openmagia':entry}},'codex_command':(subprocess.list2cmdline if sys.platform=='win32' else shlex.join)(['codex','mcp','add','openmagia','--env','OPENMAGIA_URL='+entry['env']['OPENMAGIA_URL'],'--',entry['command'],*entry['args']]),'codex_toml':toml,'transport':'stdio','tools':list(openmagia_mcp.SCHEMAS),'agent_instructions':AGENT_GUIDE}


def self_test(app):
    entry=setup(app)['configuration']['mcpServers']['openmagia']
    messages=[{'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-03-26','capabilities':{},'clientInfo':{'name':'OpenMagia Settings','version':'1.0'}}},{'jsonrpc':'2.0','method':'notifications/initialized'},{'jsonrpc':'2.0','id':2,'method':'tools/list'},{'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'inspect_project','arguments':{}}}]
    try:
        result=subprocess.run([entry['command'],*entry['args']],input='\n'.join(json.dumps(m) for m in messages)+'\n',capture_output=True,text=True,env={**os.environ,**entry['env']},timeout=20)
    except (OSError,subprocess.TimeoutExpired):raise ValueError('MCP did not respond. Keep OpenMagia running and try again.') from None
    try:
        replies={r['id']:r for r in map(json.loads,result.stdout.splitlines())}
        if result.returncode or any('error' in replies[key] for key in (1,2,3)) or replies[3]['result'].get('isError'):raise ValueError('failed')
        return {'ok':True,'tools':len(replies[2]['result']['tools']),'message':'MCP handshake, tool discovery and project inspection passed.'}
    except (KeyError,ValueError,TypeError):raise ValueError('Could not connect to the editor through MCP. Keep OpenMagia running and try again.') from None
