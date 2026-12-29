from join import *
from collections import Counter
def load(n):return list(csv.reader(open('data/'+n+'.csv',encoding='utf-8-sig')))[1:]
cities=load('城市核对');districts=load('县区汇总');rows=load('角落明细')
names=[x+('' if x.endswith('区') else '市') for x in Path('cities.txt').read_text(encoding='utf-8-sig').split()]
print('menu',len(names),'city',len(cities),'rows',len(rows),'page',sum(int(r[2]) for r in cities),'groups',len(districts))
for f in sorted(Path('raw').glob('c??.json')):
 j=int(f.stem[1:]);h,g,o=json.loads(f.read_text(encoding='utf8'))
 if h[0][0].split('共')[0]!=names[j]:print('WRONG CITY',j,h[0])
 if 0 in o[1:]:print('seam',j,o)
for r in cities:
 if r[4]!='0':print('difference',r)
assert len(rows)==sum(int(r[6]) for r in districts)
assert len(set(r[0] for r in rows))==len(rows)
for i,p,c,d,code,n,date,m,note,src,file,y,ocr,*rest in rows:
 assert Path(file).exists() and datetime.date.fromisoformat(date)
 if not d or not p or not n or names[int(i[:2])]!=c:print('check',i,c,n)
for prov,c,d,code,date,end,total,*_ in districts:
 dates=[r[6] for r in rows if r[2:4]==[c,d]]
 assert min(dates)==date and max(dates)==end and len(dates)==int(total)
if '--final' in sys.argv:
 assert len(rows)==1329 and [r[1] for r in cities]==names and all(r[4]=='0' for r in cities)
 assert all(r[1] and r[3] and r[5] and r[7]!='待核' for r in rows)
 print('PASS')

