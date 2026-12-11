import csv,sys,re
from collections import defaultdict,Counter
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import or_,and_,func
from app.database import SessionLocal
from app.models import Branch,Provider
from app.routers import providers
from app.overture_publication import lookup_postcodes
from app.candidate_quality import is_valid_uk_postcode
s=SessionLocal(); base=s.query(Branch,Provider).join(Provider).filter(Branch.status=='published',Provider.status=='published',providers._service_source_policy(),providers._human_service_filter()); items=[]
for b,p in base.all():
 n=(b.branch_name or '').lower();typ=p.provider_type; categories=[]
 if typ=='funeral_director':categories.append('Funeral directors')
 if typ=='direct_cremation':categories.append('Direct cremation')
 if typ=='cemetery':categories.append('Cemeteries')
 if typ=='crematorium' or (typ=='cemetery' and ('cemetery' in n or 'cemeteries' in n) and ('crematorium' in n or 'crematoria' in n) and not ('institute' in n or 'association' in n)):categories.append('Crematoria')
 if categories:items.append((b.id,b.postcode,categories))
allowed={r[0] for r in s.query(Branch.id).join(Provider).filter(Branch.status=='published',Provider.status=='published',providers._service_source_policy(),providers._human_service_filter(),Provider.provider_type=='funeral_director',providers._obvious_non_director_filter()).all()}
items=[(i,p,[c for c in cats if c!='Funeral directors' or i in allowed]) for i,p,cats in items]
name=func.lower(Branch.branch_name); explicit=or_(*[name.like('%'+t+'%') for t in ('woodland burial','woodlands burial','woodland cemetery','natural burial','green burial')]); wood={r[0] for r in s.query(Branch.id).join(Provider).filter(Branch.status=='published',Provider.status=='published',providers._service_source_policy(),providers._human_service_filter(),or_(Provider.provider_type=='woodland_burial',and_(Provider.provider_type=='cemetery',or_(explicit,providers._verified_woodland_burial())))).all()}; items=[(i,p,cats+(['Woodland and natural burial'] if i in wood else [])) for i,p,cats in items];s.close()
pcs=sorted({re.sub(r'\s+',' ',(p or '').strip()).upper() for _,p,_ in items if is_valid_uk_postcode(p)});batches=[pcs[i:i+100] for i in range(0,len(pcs),100)];lookup={}
with ThreadPoolExecutor(max_workers=8) as pool:
 for r in pool.map(lookup_postcodes,batches): lookup.update(r)
groups=defaultdict(Counter); outcomes=Counter()
for i,p,cats in items:
 if not cats: continue
 p=re.sub(r'\s+',' ',(p or '').strip()).upper(); result=lookup.get(p)
 if not result: outcomes['unresolved']+=1; continue
 if result.get('country')!='England':outcomes['outside_england']+=1;continue
 council=result.get('admin_district'); code=(result.get('codes') or {}).get('admin_district')
 if not council or not code:outcomes['no_authority']+=1;continue
 outcomes['mapped']+=1
 for category in cats: groups[(council,code)][category]+=1
fields=['Local authority','ONS code','Funeral directors','Direct cremation','Cemeteries','Crematoria','Woodland and natural burial','Google search count']
w=csv.DictWriter(sys.stdout,fieldnames=fields,lineterminator='\n');w.writeheader()
for (council,code),counts in sorted(groups.items()):w.writerow({'Local authority':council,'ONS code':code,**counts,'Google search count':'Not available'})
print('META '+str(dict(outcomes))+' AUTHORITIES '+str(len(groups))+' UNIQUE_POSTCODES '+str(len(pcs)),file=sys.stderr)
