from phone import *
import pathlib
rows=[('menu0',y) for y in [1890,2092,2295,2497]]+[(f'atlas{i}',1650+round(y/0.85*3)) for i,ys in enumerate([[87,144,202],[55,112,170],[21,78,135,193],[42,100],[23,81,138,195,253]]) for y in ys]
pop=read('pop')[1616:1675,460:745]
recent=read('recent')[1386:1450,48:285]
title=read('01_00')[160:235,155:430]
end=read('01_02')[2300:2368,54:299]
def find(im,t,x=0,y=0,w=1200):
 v,k=match(im[y:,x:x+w],t)
 return v,y+k+len(t)//2
def go(i):
 f,y=rows[i//3];x=[210,600,990][i%3]
 t=read(f)[y-33:y+33,x-103:x+103]
 im=shot()
 for k in range(9):
  assert find(im,menu,0,1480,350)[0]>.94
  v,yy=find(im,t,x-130,1660,260)
  if v>.89:break
  print('scroll',i,v,yy)
  if k==0 and i>=24:act('input swipe 600 2500 600 1750 445');time.sleep(.95)
  else:scroll()
  im=shot()
 else:raise ValueError(i)
 print('select',i,v,yy)
 act(f'input tap {x} {yy};sleep 1.45')
 im=shot()
 for k in range(4):
  if find(im,pop,390,1500,420)[0]>.55:
   act('input tap 600 1645;sleep 0.65');im=shot()
  else:break
 v,y=find(im,recent,0,900,320)
 print('recent',v,y)
 assert v>.9
 cv.imwrite(f'raw/h{i:02}.png',im)
 act(f'input tap 1040 {y};sleep 1.1;input tap 1060 490;sleep 0.55')
 for j in range(25):
  im=shot(f'{i:02}_{j:02}')
  assert find(im,title,80,105,420)[0]>.95
  v,y=find(im,end,0,253,360)
  print(i,j,v,y)
  if v>.93:break
  act('input swipe 580 2320 580 1040 810;sleep 0.65')
 else:raise ValueError('end')
 pathlib.Path(f'raw/{i:02}.ok').touch()
 act('input tap 90 196;sleep 0.65;input tap 1020 560;sleep 0.5')
if __name__=='__main__':
 for i in [i for i in range(int(sys.argv[1]),int(sys.argv[2])) if i!=1]:go(i)



