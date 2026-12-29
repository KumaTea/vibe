import os,sys,re,json,datetime
from pathlib import Path
from phone import cv,np
sys.path.insert(0,os.environ.get('RAPIDOCR_SCRIPTS','./rapidocr/scripts'))
from ocr_cli import build_engine
from rapidocr.ch_ppocr_rec import TextRecInput
e=build_engine()
def crop(a,th=130):
 x=np.flatnonzero(a[:,:,1].max(0)>th)
 return a[:,max(0,x.min()-9):x.max()+10] if len(x) else a
def rec(a):
 r=e.text_rec(TextRecInput(img=a))
 return list(zip(r.txts,map(float,r.scores)))
def get(i):
 files=sorted(Path('raw').glob(f'{i:02}_??.png'))
 rows=[];over=[]
 for j,p in enumerate(files):
  im=cv.imread(str(p))
  if not j:head=rec([crop(im[312:389,48:870]),crop(im[454:531,48:720])])
  pts=np.flatnonzero(im[:,875:1059,1].max(1)>88)
  ys=[int(x.mean()) for x in np.split(pts,np.where(np.diff(pts)>6)[0]+1) if len(x)>=21 and (570 if not j else 290)<x.mean()<2641 and im[int(x.mean())-12:int(x.mean())+12,303:805,1].max()>170]
  ys=[y for y in ys if im[y-12:y+12,882:955,1].max()>95]
  if not ys:continue
  names=rec([crop(im[y-36:y+30,295:870]) for y in ys])
  dates=rec([cv.convertScaleAbs(im[y-22:y+22,870:1065],alpha=2.6,beta=-86) for y in ys])
  new=[[n,d,p.name,y,s,t] for (n,s),(d,t),y in zip(names,dates,ys)]
  k=0
  for m in range(1,min(len(new),len(rows))+1):
   if sum(a[0]==b[0] for a,b in zip(rows[-m:],new[:m]))>=m*.65:k=m
  over.append(k);rows+=new[k:]
 print(i,head,len(rows),over,[(r[0],r[1]) for r in rows if not re.fullmatch(r'20\d\d\.\d\d\.\d\d',r[1])][:3])
 Path(f'raw/c{i:02}.json').write_text(json.dumps([head,rows,over],ensure_ascii=False),encoding='utf8')
import time
for cycle in range(160):
 for i in range(63):
  if (i==1 or Path(f'raw/{i:02}.ok').exists()) and not Path(f'raw/c{i:02}.json').exists():get(i)

 if Path('raw/c62.json').exists():break
 time.sleep(7)
