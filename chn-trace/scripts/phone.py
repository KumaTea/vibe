import os,cv2 as cv,numpy as np,subprocess as sp,time,sys
def adb(*a):return sp.check_output(['adb','-s',os.environ.get('ADB_SERIAL','127.0.0.1:5555'),*a],timeout=18)
def act(s):adb('shell',s)
def shot(f='test'):
 b=adb('exec-out','screencap','-p')
 im=cv.imdecode(np.frombuffer(b,np.uint8),1)
 assert im.shape==(2670,1200,3)
 open('raw/'+f+'.png','wb').write(b)
 cv.imwrite('screen.jpg',cv.resize(im,(400,890)))
 return im
def match(im,t):
 _,v,_,(x,y)=cv.minMaxLoc(cv.matchTemplate(im,t,cv.TM_CCOEFF_NORMED))
 return round(v,3),y
def read(f):return cv.imread('raw/'+f+'.png')
menu=read('menu0')[1550:1630,40:300]
def scroll():
 act('input swipe 600 2450 600 1920 950')
 time.sleep(.55)
if __name__=='__main__':
 a=[]
 for i in range(7):
  im=shot('atlas'+str(i))
  assert match(im,menu)[0]>.9
  a.append(cv.resize(im[1650:],(340,289)))
  cv.imwrite('atlas.jpg',np.hstack(a))
  if i and np.mean(cv.absdiff(a[-1],a[-2]))<1:break
  scroll()
