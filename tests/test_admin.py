import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from admin_core import authorized, login, collection_lock, run_batch
from collect import API, CollectionLimit, make_config, get_or_create_dataset
from storage import Store

class TestAdmin(unittest.TestCase):
    def test_auth(self):
        pwd='a sufficiently long example password for testing'
        self.assertEqual(login('',pwd)[0],'disabled')
        self.assertEqual(login(pwd,'wrong')[0],'invalid')
        status,grant=login(pwd,pwd)
        self.assertEqual(status,'ok')
        self.assertTrue(authorized(pwd,grant))
        self.assertFalse(authorized(pwd+'changed',grant))
        self.assertFalse(authorized(pwd,(grant[0],time.monotonic()-1)))
    def test_lock(self):
        with collection_lock():
            with self.assertRaises(RuntimeError):
                with collection_lock(): pass
        with collection_lock(): pass
    def test_config(self):
        cfg=make_config(32,2024,2025,['CH','DE','CH'])
        self.assertEqual(cfg['countries'],['CH','DE'])
        with self.assertRaises(ValueError): make_config(32,2025,2024,['CH'])
        with self.assertRaises(ValueError): make_config(32,2024,2025,['CH'],extra={'bad':['I123']})
    def test_budget(self):
        api=API(limit=0,key='test')
        try:
            with self.assertRaises(CollectionLimit): api.get('works',{})
            self.assertEqual(api.calls,0)
        finally: api.session.close()
    def test_batch_and_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'test.sqlite',dsn='')
            cfg=make_config(32,2024,2025,['CH'])
            inst=[dict(id='I1',name='Test A',country='CH')]
            with patch('collect.institutions',return_value=inst) as discovery:
                d=get_or_create_dataset(store,None,cfg)
                self.assertEqual(get_or_create_dataset(store,None,cfg)['id'],d['id'])
                discovery.assert_called_once()
            api=SimpleNamespace(calls=0,cost_usd=0.,cost_reported=0)
            payload=dict(n=1,subfields={'3201':1},works=[])
            with patch('admin_core.get_slice',side_effect=[payload,CollectionLimit('limit')]):
                result=run_batch(store,api,d,2)
            self.assertEqual(result['completed'],1)
            self.assertEqual(store.done(d['id']),{('I1',2024)})
            with patch('admin_core.get_slice',return_value=payload) as fetch:
                result=run_batch(store,api,d,2)
            self.assertEqual(result['done'],2)
            fetch.assert_called_once_with(api,cfg,'I1',2025)

if __name__=='__main__': unittest.main()
