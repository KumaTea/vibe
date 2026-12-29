import os
from audit import *
sys.path.insert(0,os.environ.get('RAPIDOCR_SCRIPTS','./rapidocr/scripts'))
from ocr_cli import build_engine
from rapidocr.ch_ppocr_rec import TextRecInput
e=build_engine()
imgs=[];keys=[]
for i,c,n,d,p,y,s,t,left,a in getrows():
 if int(i[:2])<int(sys.argv[1]):continue
 right=np.flatnonzero(a[:,155:870].max(0)>145)[-1]+156
 img=255-cv.normalize(a[:,max(0,left-8):right+9],None,0,255,cv.NORM_MINMAX)
 imgs.append(cv.cvtColor(img,cv.COLOR_GRAY2BGR));keys.append((i,n,left,right))
for j in range(0,len(imgs),48):
 r=e.text_rec(TextRecInput(img=imgs[j:j+48]))
 for (i,n,l,h),m in zip(keys[j:j+48],r.txts):
  if n!=m or abs((h-l+4)/42-len(n))>.45:print(i,n,m,l,h)
