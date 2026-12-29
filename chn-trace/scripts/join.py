import csv,json,re,datetime,collections,sys
from pathlib import Path
areas={r['id']:r for r in csv.DictReader(open('area.csv',encoding='utf-8-sig'))}
towns=collections.defaultdict(list)
counties={}
for a in areas.values():
 if a['deep']=='2':
  c=areas[a['pid']];p=areas[c['pid']]
  counties[c['ext_name'],a['ext_name']]=(p['ext_name'],a['id'])
 if a['deep']=='3':
  d=areas[a['pid']];c=areas[d['pid']]
  towns[c['ext_name']].append((a['ext_name'],d['ext_name'],'AreaCity',a['id']))
for p in json.load(open('divisions.json',encoding='utf8')):
 for c in p['children']:
  city=p['name'] if c['name']=='市辖区' else c['name']
  for d in c.get('children',[]):
   for t in d.get('children',[]):
    towns[city].append((t['name'],d['name'],'统计区划',t['code']))
def stem(t):return re.sub('(街道办事处|办事处|街道|乡|镇|地区)$','',t)
def lookup(c,n):
 for fn in [lambda x:x,stem]:
  a=[r for r in towns[c] if fn(r[0])==fn(n)]
  if a:return a
 return []
def data():
 for f in sorted(Path('raw').glob('c??.json')):
  h,rows,o=json.loads(f.read_text(encoding='utf8'))
  c=h[0][0].split('共')[0]
  k=int(re.search(r'\d+',h[1][0])[0])
  if k!=len(rows):print('COUNT',f,c,k,len(rows))
  last='2100'
  for j,(n,d,p,y,s,t) in enumerate(rows):
   try:date=datetime.datetime.strptime(d,'%Y.%m.%d').date().isoformat()
   except:date=d;print('DATE',p,y,d)
   if date>last:print('ORDER',p,y,d)
   last=date
   yield f.stem[1:]+'-'+str(j+1).zfill(3),c,n,date,p,y,s,t,k
if __name__=='__main__':
 a=list(data())
 for i,c,n,d,p,y,s,t,k in a:
  x=lookup(c,n); ds=set(r[1] for r in x)
  if len(ds)!=1 or (c,next(iter(ds))) not in counties or s<.96 or (x and x[0][0]!=n):
   print(i,c,n,round(s,2),'/'.join(sorted(ds)),x[0][0] if x and x[0][0]!=n else '')
 print(len(a),len(set(r[1] for r in a)))
