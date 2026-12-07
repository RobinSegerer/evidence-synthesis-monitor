import unittest
from unittest.mock import patch
from affiliations import resolve_swiss, combine_mappings, focus_label
from collect import filters

class TestAffiliations(unittest.TestCase):
    def test_resolve(self):
        class API:
            def get(self,endpoint,params):
                name=params['search']
                return {'results':[{'id':'https://openalex.org/I123','display_name':name,'country_code':'CH','type':'healthcare'}]}
        with patch('affiliations.SWISS_HOSPITALS',{'I1850255':[(True,['University Hospital of Basel'])]}):
            mapping,audit=resolve_swiss(API())
        self.assertEqual(mapping,{'I1850255':['I123']})
        self.assertEqual(audit[0]['status'],'zugeordnet')
    def test_missing_required(self):
        class API:
            def get(self,*args): return {'results':[]}
        with self.assertRaises(RuntimeError): resolve_swiss(API())
    def test_duplicate(self):
        with self.assertRaises(ValueError): combine_mappings({'I1':['I3']},{'I2':['I3']})
    def test_filter_union(self):
        cfg={'field_id':27,'language':'en','extra_affiliations':{'I1':['I2','I2']}}
        self.assertIn('authorships.institutions.id:I1|I2',filters(cfg,'I1',2025))
        self.assertEqual(focus_label('I202697423'),'Zürich')
