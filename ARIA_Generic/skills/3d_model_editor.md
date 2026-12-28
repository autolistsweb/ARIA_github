---
name: 3d_model_editor
description: "ARIA's 3D Model Editor skill — texture patching, pose editing, and clothing tools. Triggers include: skin patch, model editor, magic wand, wand, clothing, pose, joint, drag joint, recolor, remove clothing, brush size, preview pose, apply pose."
---

# 3D Model Editor

Open via Studio → Model Editor tab.  Three sections switchable at the top:
**Texture Patch | Pose | Clothing**

---

## Clothing section

### Magic Wand
Click on a garment region on the 3D model surface to flood-fill and select
that garment.

**Brush Size buttons** (S / M / L / XL):
- S = 30 hops — fine detail, small area
- M = 80 hops — medium patch
- L = 200 hops — full garment piece (default)
- XL = 500 hops — whole connected region

**Wand Tolerance slider**: lower = more colour-precise selection; higher = grabs nearby shades too.

After selecting:
- **Remove** — deletes the selected garment geometry
- **Recolor** — changes the garment colour
- **Swap…** — replaces with a different model file
- **Undo** — reverts last clothing edit
- **Apply to Model** — pushes geometry changes to the live model

### Orbit / Move (drag)
Switch tool from the Tool row. In Orbit: left-drag to rotate, scroll to zoom.
In Move (drag): drag to translate the selected garment in 3D.

---

## Pose section

### Joint dots
The overlay shows 14 anatomical joint dots (head, neck, spine, shoulders, elbows,
wrists, hips, knees).

**How to pose** (no 10-minute wait):
1. Drag any joint dot to move it (the dot moves instantly — no full render triggered)
2. When satisfied with joint positions, click **▶ Preview Pose**
3. ARIA computes LBS (Linear Blend Skinning) deformation and renders the posed mesh (~10 s on large models)
4. Click **↺ Reset** to go back to rest pose
5. Click **💾 Save Rig** to persist the skeleton layout

> Tip: you can move multiple joints before clicking Preview Pose — no need to wait between each one.

### Applying pose permanently
Click **Apply to Model** to push the posed vertex positions into the live model
(requires the model to have been opened via the Model Viewer → Send to Editor path).

---

## Texture Patch section

- **Magic Wand** — select a region by colour similarity in UV/texture space
- **Box Select** — drag a rectangle over the rendered surface
- **Suggest Areas** — auto-detects problem regions (holes, flat patches)
- **Dest (click)** — click to set paste destination
- **Stretch (drag)** — push/warp texture pixels on the 3D surface
- Cut / Copy / Paste / Undo / Save Texture / Apply to Model

---

## Colour issues / display tips
If the display looks wrong (amber/orange tint stuck on screen):
- The tint is the Wand selection highlight — click Orbit mode and the selection clears
- If the panel appears frozen, switch sections (e.g. back to Texture Patch) then back — this resets the render state
- Very large models (200k+ vertices) take 10–12 seconds per render; status bar shows progress

## Supported model formats
OBJ with MTL/texture, FBX (embedded texture). PLY files are read-only (no UV texture to edit).
