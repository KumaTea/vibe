from join import *
from collections import defaultdict,Counter
fix={}
for line in Path('fixes.txt').read_text(encoding='utf-8-sig').splitlines():
 if not line.strip():continue
 key,*a=line.split(maxsplit=3);fix[key]=a
def resolve(i,c,n):
 corr=fix.get(i,['*'])
 if corr[0]!='*':n=corr[0]
 x=lookup(c,n)
 ds=sorted(set(r[1] for r in x))
 valid=[d for d in ds if (c,d) in counties]
 note=''
 if len(corr)>1:d=corr[1];method='推定';note=corr[2]
 elif len(valid)==1:
  d=valid[0];method='同城同名'
  if x[0][0]!=n:method='后缀差异';note=x[0][0]
  if len(ds)>1:method='区划对照';note='统计口径另列'+'、'.join(v for v in ds if v!=d)
 else:
  print('UNRESOLVED',i,c,n,ds);return n,'','','','待核','、'.join(ds),''
 if note.startswith('名称明示'):method='名称明示'
 if note.startswith('区划更新'):method='区划更新'
 prov,code=counties[c,d]
 source='+'.join(dict.fromkeys(r[2] for r in x if r[1]==d))
 if c=='东莞市':method='市直管';note='无县级建制，按市归组'
 if c=='香港特别行政区':
  d=n;code='';method='香港分区';note='按高德分区原名归组'
 return n,prov,d,code,method,note,source
out=Path('data');out.mkdir(exist_ok=True)
def write(name,fields,rows):
 with (out/(name+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.writer(f);w.writerow(fields.split());w.writerows(rows)
detail=[];county=defaultdict(list);city=defaultdict(list);tot={}
for i,c,raw,date,p,y,s,t,k in data():
 n,prov,d,code,method,note,source=resolve(i,c,raw)
 row=[i,prov,c,d,code,n,date,method,note,source,'raw/'+p,y,raw]
 for table in ['AreaCity','统计区划']:
  row.append('、'.join(sorted(set(r[1] for r in lookup(c,n) if r[2]==table))))
 detail.append(row);county[prov,c,d,code].append(row);city[c].append(row);tot[c]=k
fields='编号 省级 高德城市 县区归组 区划码 高德角落 点亮日期 归属方式 归属说明 匹配表 来源截图 行中心Y OCR初读 AreaCity候选 统计区划候选'
write('角落明细',fields,detail)
write('归属复核',fields,[r for r in detail if r[7] not in ('同城同名','市直管','香港分区')])
summary=[]
for k,g in county.items():
 dates=[r[6] for r in g];first=min(dates)
 summary.append([*k,first,max(dates),len(g),'、'.join(r[5] for r in g if r[6]==first),sum(r[7]=='推定' for r in g),min((r[6] for r in g if r[7] not in ('推定','待核')),default='')])
write('县区汇总','省级 高德城市 县区归组 区划码 最早点亮日期 最近新增日期 已点亮角落数 首日点亮角落 推定条数 排除推定后最早日期',sorted(summary,key=lambda x:(x[4],x[3])))
for f in sorted(Path('raw').glob('c??.json')):
 h,g,o=json.loads(f.read_text(encoding='utf8'))
 if not g:
  c=h[0][0].split('共')[0]
  assert '0' in h[1][0]
  city[c]=[];tot[c]=0
write('城市核对','省级 高德城市 页面已点亮数 明细数 差额 县区归组数 首次点亮 最后新增 计数截图',[[g[0][1],c,tot[c],len(g),len(g)-tot[c],len(set(r[3] for r in g)),min(r[6] for r in g),max(r[6] for r in g),g[0][10]] if g else [next(v[0] for key,v in counties.items() if key[0]==c),c,0,0,0,0,'','','raw/'+str(j).zfill(2)+'_00.png'] for j,c in enumerate([x+('' if x.endswith('区') else '市') for x in Path('cities.txt').read_text(encoding='utf-8-sig').split()]) if c in city for g in [city[c]]])
print(len(detail),len(city),len(county),Counter(r[7] for r in detail),min(r[6] for r in detail),max(r[6] for r in detail))
print('duplicates',[(k,n) for k,n in Counter((r[2],r[3],r[5]) for r in detail).items() if n>1])




