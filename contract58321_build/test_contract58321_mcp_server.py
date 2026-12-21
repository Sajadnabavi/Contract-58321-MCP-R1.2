import unittest
from fastapi.testclient import TestClient
from contract58321_mcp_server import app, _health, execute_tool

class MCPBridgeTests(unittest.TestCase):
    def setUp(self): self.client=TestClient(app)
    def test_health_is_explicit_about_missing_live_adapter(self):
        r=self.client.get('/health'); self.assertEqual(r.status_code,200)
        d=r.json(); self.assertEqual(len(d['engines']),4)
        self.assertIn('REQUIRES_TOKEN',d['live_data_adapter'])
        self.assertTrue(d['fail_closed'])
    def test_initialize_and_tool_discovery(self):
        r=self.client.post('/mcp',json={'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-03-26'}})
        self.assertEqual(r.status_code,200); self.assertIn('tools',r.json()['result']['capabilities'])
        r=self.client.post('/mcp',json={'jsonrpc':'2.0','id':2,'method':'tools/list','params':{}})
        self.assertEqual(len(r.json()['result']['tools']),3)
    def test_health_tool_call(self):
        r=self.client.post('/mcp',json={'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'contract58321_health','arguments':{}}})
        self.assertFalse(r.json()['result']['isError'])
    def test_bad_execute_payload_is_blocked_before_engine_run(self):
        r=self.client.post('/mcp',json={'jsonrpc':'2.0','id':4,'method':'tools/call','params':{'name':'contract58321_execute_match','arguments':{}}})
        self.assertIn('error',r.json())
    def test_unknown_method(self):
        r=self.client.post('/mcp',json={'jsonrpc':'2.0','id':5,'method':'not-a-method','params':{}})
        self.assertEqual(r.json()['error']['code'],-32601)

if __name__=='__main__': unittest.main()