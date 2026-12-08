import unittest
from collect import get_slice, make_config, affiliation_ids

class TestLargeAffiliations(unittest.TestCase):
    def test_exact_union_across_batches(self):
        cfg=make_config(32,2025,2025,['CH'],extra={'I1':['I'+str(i) for i in range(2,102)]})
        cfg['search_terms']=['review']
        class API:
            def __init__(self): self.counts=[]
            def pages(self,endpoint,params):
                f=params['filter']
                ids=f.split('authorships.institutions.id:')[1].split(',')[0].split('|')
                self.counts.append(len(ids))
                items=[1,2] if len(ids)==100 else [2,3]
                if 'title.search:' in f: items=[2]
                for k in items:
                    yield {'id':f'https://openalex.org/W{k}','primary_topic':{'subfield':{'id':'https://openalex.org/subfields/3201'}},'display_name':'Systematic review','authorships':[]}
        api=API()
        result=get_slice(api,cfg,'I1',2025)
        self.assertEqual(result['n'],3)
        self.assertEqual(result['subfields'],{'3201':3})
        self.assertEqual(len(result['works']),1)
        self.assertEqual(api.counts,[100,1,100,1])
    def test_duplicate_affiliations(self):
        cfg=make_config(32,2025,2025,['CH'],extra={'I1':['I2','I2']})
        self.assertEqual(affiliation_ids(cfg,'I1'),['I1','I2'])
