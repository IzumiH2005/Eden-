#!/usr/bin/env python3
"""facelm: the 478 MediaPipe face landmarks of each image (photos, and the game's unwrapped face colour texture), for facephoto.py.
python facelm.py <face_landmarker.task> image [image ...]   ->  <image>.lm.npy (478 x 3: x, y in pixels, z scaled like x) and a .lm.jpg check
Needs mediapipe (tasks API) and its face_landmarker.task model; the files are written in the current directory."""
import sys, numpy as np, mediapipe as mp, cv2
from mediapipe.tasks.python import vision, BaseOptions
det=vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=sys.argv[1]),num_faces=1,output_facial_transformation_matrixes=True))
for p in sys.argv[2:]:
    im=cv2.cvtColor(cv2.imread(p),cv2.COLOR_BGR2RGB)
    r=det.detect(mp.Image(image_format=mp.ImageFormat.SRGB,data=np.ascontiguousarray(im)))
    if not r.face_landmarks: print(p,'no face'); continue
    L=np.array([[l.x*im.shape[1],l.y*im.shape[0],l.z*im.shape[1]] for l in r.face_landmarks[0]])
    np.save(p.split('/')[-1]+'.lm.npy',L); np.save(p.split('/')[-1]+'.mat.npy',np.array(r.facial_transformation_matrixes[0]))
    print(p,L.shape,L[:,0].min(),L[:,0].max(),L[:,1].min(),L[:,1].max())
    v=im.copy()
    for x,y,z in L: cv2.circle(v,(int(x),int(y)),max(1,im.shape[1]//500),(0,255,0),-1)
    cv2.imwrite(p.split('/')[-1]+'.lm.jpg',cv2.cvtColor(v,cv2.COLOR_RGB2BGR))
