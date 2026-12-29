from join import *
import cv2 as cv,numpy as np
a=list(data()); b=[]
for j,(i,c,n,d,p,y,s,t,k) in enumerate(a):
 if int(i[:2])<int(sys.argv[1]):continue
 x=lookup(c,n); ds=set(r[1] for r in x)
 if len(ds)!=1 or (c,next(iter(ds))) not in counties or (x and x[0][0]!=n) or len(n)<3 or t<.94:
  print(i,c,n,'/'.join(sorted(ds)),x[0][0] if x and x[0][0]!=n else '',','.join(r[2] for r in a[max(0,j-2):j]+a[j+1:j+3]))
  z=cv.imread('raw/'+p)[y-34:y+31,80:1140].copy()
  cv.putText(z,i,(520,40),0,.8,(50,200,255),2);b.append(z)
if b:cv.imwrite('verify.jpg',cv.resize(np.vstack(b),None,fx=.68,fy=.68))
print(len(a),len(set(r[1] for r in a)))
