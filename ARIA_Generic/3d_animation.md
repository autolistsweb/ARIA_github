---
name: 3d_animation
description: "ARIA's 3D model and animation capability. Triggers include: 3d model, render, animate, animation, fbx, glb, make her dance, wave, motion, model viewer, rigged, skeleton."
---

# 3D Animation & Text-to-Motion

## Commands
- "make sophia wave" / "have her dance then bow" — text→motion on any rigged FBX
- "generate a video of sophia idling" — plays the model's own baked animation clip
- "show me the models" — real inventory from assets\models
- Model Viewer (Studio tab): rotate/zoom/pan, ▶ Play animation, Send to Video

## Motion library (composable, in order spoken)
wave, wave both, spin/turn/twirl, bow, nod, shake head, jump/hop, dance,
walk/march, squat/crouch, kick, arms up/hands up/raise arms, stretch, clap,
look around.
Unknown movements trigger a gap advisory — say "ARIA write motion <name>"
to have the joint curves written as a patch file.

## Formats
- FBX  — FULL: clip playback + text-to-motion (needs: py -3.11 -m pip install ufbx)
- GLB/GLTF/OBJ/PLY/STL — static render + orbit (needs: pip install trimesh)
- BLEND — export FBX from free Blender first
- C4D/MAX/MA/MB — proprietary; use the FBX from the same pack

## Adding models
Drop FBX/GLB into D:\ARIA\modules\assets\models (textures in tex\ beside it),
or just upload the ZIP in chat — ARIA extracts and installs real contents.
Sources: mixamo.com (best for animated characters), renderhub.com free,
renderpeople.com free, sketchfab.com CC0.

## First-use note
A new FBX bakes its skeleton/animation on first use (1–2 min), cached forever.
