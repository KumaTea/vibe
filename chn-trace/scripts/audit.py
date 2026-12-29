from join import *
from phone import cv,np
from itertools import groupby
def getrows():
 for p,g in groupby(data(),lambda x:x[4]):
  im=cv.imread('raw/'+p)
  for i,c,n,d,p,y,s,t,k in g:
   a=im[y-31:y+30,:,1]
   pts=np.flatnonzero(a[:,155:850].max(0)>150)+155
   gaps=np.where((np.diff(pts)>20)&(pts[:-1]<310))[0]
   left=pts[gaps[0]+1] if len(gaps) else 0
   yield i,c,n,d,p,y,s,t,left,a
if __name__=='__main__':
 digits=collections.defaultdict(list);b=[]
 for i,c,n,d,p,y,s,t,left,a in getrows():
  if int(i[:2])>=int(sys.argv[1]) and (left<296 or left>330 or abs((np.flatnonzero(a[:,155:850].max(0)>150)[-1]+155-left+4)/42-len(n))>.44):
   b.append((i,n,a[:,100:870].copy()))
  for ch,x in zip(d.replace('-',''),[879,899,919,939,969,989,1019,1039]):
   digits[ch].append((i,a[17:44,x:x+19].copy()))
 templates={ch:np.median([x[1] for x in g],axis=0) for ch,g in digits.items()}
 for ch,g in digits.items():
  for i,img in g:
   err,r=min((abs(img-m).mean(),k) for k,m in templates.items())
   if r!=ch or err>12:print('digit',i,ch,r,err)
 for i,n,img in b:cv.putText(img,i,(540,40),0,.8,255,2)
 print('verify',len(b))
 if b:cv.imwrite('width.jpg',cv.resize(np.vstack([r[-1] for r in b]),None,fx=.65,fy=.65))
