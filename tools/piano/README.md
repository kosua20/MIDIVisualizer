# .piano export (the upright piano for the mod)

Moved here from the Upright-Piano repo (28.11.2026): that repo now holds only the Unity piano.

`anim/export_upright.py` turns the owner's model into `upright.piano`, the mod's model format (meshes, materials,
textures, the action's tables). The model is `model/keyboard.stl` of the Upright-Piano repo:

    PIANO_STL=~/Developer/upright-piano/model/keyboard.stl python3 anim/export_upright.py upright.piano

(or put the model at `tools/piano/model/keyboard.stl`). `anim/template.pkl` is the reference action
(`anim/freeze_template.py` rebuilds it from a `.piano`). `anim/upright_ref.py` reads a `.piano` and computes the
action's tables; Upright-Piano's `gltf/passport.json` was computed by it. Textures: `textures/` (CC0, README there).
The generated `upright.piano` is not kept in git.
