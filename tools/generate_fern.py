"""Original procedural nature image. Development only: NumPy and Pillow.

No photograph or external artwork is an input. Seed 148 renders fern pinnae,
veins, soft depth of field and sensor grain. The output is dedicated to CC0.
Run from the repository root: python tools/generate_fern.py
"""
from pathlib import Path
import math,random
import numpy as np
from PIL import Image,ImageDraw,ImageFilter

rng=random.Random(148);w,h=1200,900
y,x=np.mgrid[0:h,0:w];noise=np.random.default_rng(148).normal(0,1,(h,w))
light=np.exp(-((x-820)**2+(y-200)**2)/650000)
rgb=np.stack([18+30*light,35+44*light,25+18*light],axis=-1)
image=Image.fromarray(np.uint8(np.clip(rgb+noise[:,:,None]*2,0,255))).convert('RGB')
blur=Image.new('RGB',(w,h),(20,40,28));d=ImageDraw.Draw(blur)
for _ in range(200):
 cx,cy=rng.randrange(w),rng.randrange(h);r=rng.randrange(8,120)
 d.ellipse((cx-r,cy-r,cx+r,cy+r),fill=(rng.randrange(20,65),rng.randrange(50,105),rng.randrange(30,62)))
image=Image.blend(image,blur.filter(ImageFilter.GaussianBlur(35)),.6)
for origin,angle,length,soft in [((140,1000),-1.4,1000,4),((1300,100),2.65,1100,5),((-180,680),-.65,1150,1.2),((440,1080),-1.25,1220,0)]:
 layer=Image.new('RGBA',(w,h));draw=ImageDraw.Draw(layer)
 axis=np.array([math.cos(angle),math.sin(angle)]);normal=np.array([-axis[1],axis[0]])
 stem=[]
 for j in range(35):
  t=j/34;center=np.array(origin)+axis*length*t+normal*90*math.sin(t*2)
  stem.append(tuple(center))
  if j<2:continue
  for side in (-1,1):
   span=(math.sin(math.pi*t)**.65)*length*.21
   end=center+normal*side*span+axis*length*.085
   direction=end-center;unit=direction/max(np.linalg.norm(direction),1)
   cross=np.array([-unit[1],unit[0]])
   width=length*.014*(1-t*.6)
   points=[]
   for sign,values in ((1,np.linspace(0,1,36)),(-1,np.linspace(1,0,36))):
    for u in values:
     edge=math.sin(math.pi*u)**.8*width*(.87+.13*math.cos(u*math.pi*22))
     point=center+direction*u+cross*(sign*edge)+axis*math.sin(u*math.pi)*length*.016
     points.append(tuple(point))
   shade=rng.randrange(-12,14);base=(61+shade,100+shade,48+shade,255)
   draw.polygon(points,fill=base)
   # A warm lit edge, central rachis and fine secondary veins.
   draw.line(points[:36],fill=(108+shade,145+shade,68+shade,225),width=1)
   draw.line([tuple(center),tuple(end)],fill=(137+shade,151+shade,83+shade,180),width=1)
   for u in np.linspace(.16,.86,10):
    mid=center+direction*u+axis*math.sin(u*math.pi)*length*.016
    for sign in (-1,1):
     edge=mid+direction*.05+cross*sign*math.sin(math.pi*u)**.8*width*.85
     draw.line([tuple(mid),tuple(edge)],fill=(120+shade,145+shade,67+shade,130),width=1)
 draw.line(stem,fill=(134,147,84,230),width=3)
 if soft:layer=layer.filter(ImageFilter.GaussianBlur(soft))
 image=Image.alpha_composite(image.convert('RGBA'),layer).convert('RGB')
pixels=np.asarray(image).astype(float);pixels+=noise[:,:,None]*1.8
image=Image.fromarray(np.uint8(np.clip(pixels,0,255)))
target=Path('find_that_chat/assets/fern.jpg');target.parent.mkdir(exist_ok=True)
exif=Image.Exif();exif[270]='Original procedural fern render; tools/generate_fern.py; seed 148; CC0-1.0. No external photograph or artwork.'
image.save(target,quality=79,optimize=True,exif=exif)
print(target,target.stat().st_size)
