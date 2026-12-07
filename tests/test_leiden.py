import unittest
from leiden import iid, parse_tables, select_universe

class TestLeiden(unittest.TestCase):
    def test_full_count_joint_and_associated(self):
        countries=[a+b for a in 'ABCD' for b in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ']
        u='university_openalex_institution_id\tuniversity\tuniversity_ror_id\tcountry_code\n'
        u+=''.join(f'{i}\tUniversity {i}\tror{i}\t{countries[i%len(countries)]}\n' for i in range(1,1101))
        r='university_openalex_institution_id\taffiliated_organization_openalex_institution_id\trelation_type\taffiliated_organization_weight\n'
        r+='1\t90001\tcomponent\t1\n1\t90002\tjoint\t0.5\n2\t90002\tjoint\t0.5\n1\t90003\tassociated\t\n'
        parsed=parse_tables(u.encode(),r.encode())
        _,mapping,_,_=select_universe(parsed,countries)
        self.assertEqual(mapping,{'I1':['I90001','I90002'],'I2':['I90002']})
        _,direct,_,_=select_universe(parsed,countries,False)
        self.assertEqual(direct,{})
    def test_ids(self):
        self.assertEqual(iid('123'),'I123')
        self.assertEqual(iid('https://openalex.org/I123'),'I123')
        with self.assertRaises(ValueError): iid('wrong')
    def test_reject_incomplete_roster(self):
        with self.assertRaises(ValueError): parse_tables(b'bad',b'bad')

if __name__=='__main__': unittest.main()
