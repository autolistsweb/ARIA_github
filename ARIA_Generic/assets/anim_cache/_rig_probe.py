import sys, os, json
import zipfile, io, struct
import numpy as np
import numpy.lib.format
import ufbx
p=sys.argv[1]; out=sys.argv[2]
scene=ufbx.load_file(p, load_external_files=False)
skinned=0; bones=0
for i in range(len(scene.meshes)):
    m=scene.meshes[i]
    if len(m.skin_deformers)>0:
        skinned+=1
        if bones==0: bones=len(m.skin_deformers[0].clusters)
tv=sum(len(scene.meshes[i].vertices) for i in range(len(scene.meshes)))
info={'rigged': skinned>0 and bones>0,'meshes':len(scene.meshes),
      'vertices':tv,'bones':bones,'clips':len(scene.anim_stacks)}
json.dump(info, open(out,'w'))
print('OK'); os._exit(0)
