# Mod development tools

[SDK 0.1.0 release guide](sdk/0.1.0.md) covers exact runtime checks, compatibility reports, packaging and author CI.

Start here when building or checking a mod by hand or with an agent. Run commands from the ReStreet 2 checkout. Use the Python environment that runs ReStreet, with NumPy and Pillow. Without them, a command that needs one says so. Packing text sources works without either. Run `./restreet setup GAME.iso` once for the game rig, compilation checks and match captures. Reading a bone map, building a stadium, rendering an offline preview and packing text sources work before setup.

## First run

This example uses only generated artwork. Use a fresh work folder to keep experiments out of the installed mods.

```sh
work=$(mktemp -d)
./restreet sdk version
./restreet sdk new model visitors --into "$work"
./restreet sdk new stadium heights --into "$work"
python3 "$work/heights/make.py" --restreet .
./restreet sdk preview "$work/heights/models/stadium.glb" --out "$work/view.png" \
    --eye 10 5 7 --target -6 1 -2 --fov 65
./restreet sdk check "$work" --json
./restreet sdk shot "$work/visitors" "$work/heights" --team visitors --stadium heights --picker \
    --out "$work/run" --renderer gpu --frames 1300 --every 200
```

Open `view.png` while iterating on the mesh. Read `run/result.json`, then inspect `run/sheet.png` and the last picture for the players, venue and gameplay. Run one game at a time. A full boot can take several minutes.

## Contract for scripts and agents

- Keep source art and build tools outside the installed mods while iterating. Give `check` a pack directory or a parent containing just the packs under test. Give `shot` each pack directory separately. Installed folder names also work. With no arguments `check` scans installed packs and `shot` runs the base game.
- Run `./restreet sdk schema > "$work/schema.json"` for the shape of `content.json`. Use `sdk list players`, `sdk list teams`, `sdk list stadiums` and `sdk show TABLE` for actual identifiers. The [field reference](installing-mods.md) covers existing pack formats. New packs declare `"sdk": 2` in `mod.json`. An omitted version means 1.
- Check the exit status first. Capture stdout separately from stderr. Import, preview, version and pack print a JSON object on success. A completed `check --json` returns `packs`, `errors`, `warnings` and `metrics`, including on a validation failure. If it stops earlier, for example before setup, it prints the same report with the reason in `errors` and exits with 1. Only wrong command-line arguments (exit 2) print no report. Use `--strict` to fail on warnings too.
- Resolve errors first. Look up `metrics.players[KEY]` for bone, weighting and triangle counts, `metrics.teams[KEY]` for the five player IDs, full squad in table order and `custom_bodies` count, and `metrics.stadiums[KEY]` for actual compiled sizes. Sections can be absent on errors or when there is no corresponding content.
- Recheck the combined packs after checking one in isolation. Priority and folder name determine the merge order. Use the keys in `content.json` for `--team` and `--stadium`. The numeric IDs of a `check` or `shot` depend on the packs given. Players get the [sticky IDs](sdk.md#how-mods-stay-apart) of their own install, which `check --installed` shows.
- Converted assets are reused under the ReStreet data folder in `cache/mods`. The inputs include the model, conversion settings, game templates and converter code. See `metrics.cache.hits` and `misses`. Use `RESTREET_NO_MOD_CACHE=1 ./restreet sdk check "$work" --json` for a fresh conversion.

## Fit a player

Export a skinned humanoid in its upright rest pose with y up, facing +z and the character's left at +x. Use triangles, UV set 0 and base colour materials. Both importers accept GLB and glTF with embedded data or files inside the source folder. Export dense, uncompressed geometry. Bake complex shaders to pictures before export.

```sh
src="$work/visitors/models/body.glb"    # replace with your own rigged file
./restreet sdk import player "$src" --bones > "$work/fit.json"
# Review the inferred map before fitting.
./restreet sdk import player "$src" "$work/visitors/models/fitted.glb" \
    --config "$work/fit.json" --atlas "$work/atlas.png"
```

The second command prints a recommended `height`. In each affected `content.json` player set `"model": "models/fitted.glb"` and copy that integer to `height`. Remove any `shirt` entry. The atlas is embedded in the GLB. The optional PNG is a review copy. Update `distribution.json` if a model path changes.

All configuration fields are optional. A partial mapping overrides inference for the named joints. Use exact source joint and material names.

```json
{
  "real_height": 1.72,
  "rotate_y": 180,
  "atlas_boost": {"Face": 2},
  "bones": {"Hips": "pelvis", "Skull": "head", "LeftArm": "upper_arm.L"}
}
```

- `real_height` is the desired overall height in metres. Otherwise the source mesh height is multiplied by `metres_per_unit` (default 1). The output height accounts for the proportions of the legs and torso. `rotate_y` is in degrees.
- Targets are `pelvis`, `spine`, `chest`, `neck`, `head` and the paired `clavicle`, `upper_arm`, `forearm`, `hand`, `thigh`, `shin`, `foot`, `toe` with `.L` or `.R`. Check the pelvis, head, upper arms and thighs first. Unrecognized joints inherit their parent's class or fall back to the pelvis.
- The fitter aligns limbs to the game skeleton, combines smaller joints and reduces weights to rigid or equal pairs. The limits are 14 used bones, 30 weight combinations and one 256×256 atlas. `atlas_boost` weights the area assigned to each material. Unwrap repeating UVs before fitting. Check the hands, soles and shoulders in motion.
- For manual weighting, use `./restreet sdk rig "$work/rig.glb"` and follow [the rig guide](sdk.md). In Python with `tools` on the module path, use `sdk_player.Character(path, config).report()` and `sdk_player.fit(source, output, config, atlas=png)`.

## Make a stadium

Edit the generated `heights/make.py` for a complete example of baked ground lighting, tiled walls, goal frames and a picker picture. Rebuild with `python3 "$work/heights/make.py" --restreet .`. Keep your changes in the script because it overwrites the generated model and preview. For an existing authored scene, start with the following command and adjust the origin and scale to fit your source.

```sh
./restreet sdk import stadium court.gltf "$work/heights/models/stadium.glb" \
    --center 0 0 0 --scale 1 --rotate-y 0 --max-side 512 --drop Guides
./restreet sdk preview "$work/heights/models/stadium.glb" --out "$work/heights/preview.png"
./restreet sdk check "$work/heights" --json
```

Import reads the default static scene, flattens node transforms, subtracts the source centre, rotates about y in degrees and scales to metres. Repeat `--drop` for exact material names. Use `--mirror-x` to reflect positions and reverse winding on export. Place the floor at y = 0. The pitch spans ±16.83 m along x and ±9.35 m along z. Goals are 5.16 m wide and 1.37 m high. By default collision, match cameras and player lighting come from the base venue.

### Bring a stadium over from Blender

1. Import the generated `heights/models/stadium.glb` in Blender as a scale reference, or start with your own scene. Keep a separate `.blend` source. The pitch runs along Blender X, with Z up and one metre per unit. Put the centre spot at the origin.
2. Build the visible mesh and give textured surfaces UVs. Bake procedural materials to base colour images. Use simple flat colours on untextured objects. Keep the goals and markings aligned with the pitch dimensions above.
3. Add cameras and name the **objects**, for example `Corner` or `Overhead`. The starter includes both. Use perspective or orthographic projection. Parent transforms and roll are supported. The importer takes a static view of the scene, so bake constraints to the pose you want.
4. Export glTF 2.0 as a GLB with **Cameras** enabled, the default +Y up, and mesh compression off. Include the cameras and any collision meshes in the export selection. Save outside the generated mod directory.
5. Convert the export and use a camera name from the reported `cameras` list to make the venue picker picture.

```sh
./restreet sdk import stadium court.glb "$work/heights/models/stadium.glb"
./restreet sdk preview "$work/heights/models/stadium.glb" --camera Corner --out "$work/heights/preview.png"
./restreet sdk check "$work/heights" --json
./restreet sdk shot "$work/heights" --stadium heights --out "$work/match" --renderer gpu --frames 1100
```

The preview fits the authored camera frame into 960×540. A camera without a saved aspect ratio uses the output aspect. The camera moves with the mesh when you centre, scale, rotate or mirror it. Use either `--camera` or the manual eye, target and vertical field of view options. A preview has no effect on gameplay. To use the same camera in a match, set the stadium's `camera` field below.

### Author collision walls

By default the base stadium supplies all collision. To replace **all** its ball walls, export separate static mesh objects named `wall:7`, `wall:7.001`, `wall:15:goal` and so on. The number is the game's surface code (0–32). Westway uses 7 for its long touchline walls and 15 around the goals. Point face normals into the court. Include both ends and goal recesses, even if you only changed one side. The SDK converts these triangles to inches and omits them from the drawing and texture budget. They need no UVs or materials.

Put the walls on the edge of the base stadium's court or outside it. The game knows the court's size apart from the walls and looks at them only once the ball leaves it, so the ball goes straight through a wall inside. The import warns about those. On Westway the court ends 16.83 m (goal lines) and 9.35 m (touchlines) from the centre. For a narrower pitch start from a base with a narrower court, such as Roma.

Keep the collision mesh simple. The converter accepts up to 156 nondegenerate triangles, the largest count observed in the base venues. Check `wall_triangles` in the import report. Remove any `files.wall.dat` override before using wall objects. The match rules, goal detection and player starting positions still assume the original pitch. Check rebounds and sight lines in play.

### Tune tracking for one stadium

To keep the game's following camera clear of your stands, put `cameras` **inside the stadium entry** in `content.json`. This works for added and replacement stadiums. Each stadium gets its own settings even when several share a base.

```json
{
  "stadiums": {
    "heights": {
      "like": "westway",
      "name": "HEIGHTS",
      "model": "models/stadium.glb",
      "cameras": {
        "side": {"distance": 10.5, "pitch": 24, "fov": 45},
        "end": {"distance": 14, "pitch": 28, "fov": 40},
        "LargeEndCameraGame": {"distance": 22},
        "CloseEndCameraGame": {"pitch": 33}
      }
    }
  }
}
```

| Group | Individual profile names |
| --- | --- |
| `side` | `SideCameraGame`, `LargeSideCameraGame` |
| `end` | `EndCameraGame`, `LargeEndCameraGame`, `CloseEndCameraGame` |

Individual settings override the group one field at a time. Here the large end view starts at 22 m with 28° pitch and 40° vertical FOV. Omitted values come from the base track, including any global adjustments from enabled mods.

- `distance` sets the starting distance in metres (0.1–1000). The game keeps the original viewing side and scales event distances proportionally. A zoom from 15 m to 7.5 m becomes 10 m to 5 m if you set 10 m.
- `distance_scale` multiplies each profile's original distances by 0.5–2. Use this instead of `distance` to preserve the spacing between normal, large and close views.
- `pitch` sets the downward angle (0–89°) and `fov` the vertical field of view (1–178°). Setting pitch replaces event-specific pitch values too.

The game still chooses the target, smooths movement and triggers camera events. Test all views near corners and goals. These settings don't detect walls automatically. The side views look from negative Z (in the GLB's coordinates), so keep stands, posts and signs off that side. Choose either `cameras` for native tracking or `camera` for a single custom view.

### Set a stadium camera

For a fixed match view, set `camera` in the stadium entry in `content.json` to the name of a perspective camera in the converted GLB. This example uses the starter's overhead camera.

```json
{
  "stadiums": {
    "heights": {
      "like": "westway",
      "name": "HEIGHTS",
      "model": "models/stadium.glb",
      "camera": "Overhead"
    }
  }
}
```

The game uses the camera's position, orientation and vertical field of view. Check the framing in a match. The native 4:3 view can crop the sides of a widescreen composition. The game reflects the model's X axis, including its camera. Use `--mirror-x` on import to keep the original scene's left and right in game. Orthographic cameras work only for previews. Camera animation and custom clipping planes don't carry over to gameplay.

You can also put either of these objects in place of `"Overhead"`.

| Match view | Value of `camera` |
| --- | --- |
| Fixed sideline | `{"eye":[0,12,23], "target":[0,0,0], "fov":56, "roll":0}` |
| Follow play | `{"offset":[0,10,14], "fov":60}` |

Use metres in the converted GLB's coordinates. The centre of the pitch is `[0,0,0]`, Y points up and the goals lie along X. The follow view adds a constant offset to the game's moving, smoothed target. It keeps looking at that target. Vertical `fov` defaults to 50° (1–178°) and `roll` defaults to 0° (−180–180°).

For an existing pitch, use its file key from `./restreet sdk list stadiums` and either object in a top-level `venue_cameras` map. No stadium model is needed.

```json
{
  "venue_cameras": {
    "westway": {"offset": [0, 10, 14], "fov": 60}
  }
}
```

One override per pitch covers both side and end views during ordinary play. Replays and Gamebreakers keep their own cameras. Two added stadiums can share a base and use different cameras. Remove the override to restore the usual tracking views. Keep roofs and stands out of the camera's path.

### Tune the tracking cameras

Run `./restreet sdk list cameras` to inspect the disc's five gameplay profiles for each pitch. Filter by track or profile with e.g. `./restreet sdk list cameras WestCt`. The output gives the initial distance in metres, angles in degrees and the IDs of events that can change the camera.

To change the native tracking views across **all venues**, add a top-level `cameras` entry in `content.json`. This also works in a camera-only mod.

```json
{
  "cameras": {
    "end": {"distance_scale": 1.25, "pitch": 27},
    "side": {"fov": 46}
  }
}
```

Each view and setting is optional. Scale the original distance by 0.5–2, set the downward pitch to 0–89° or set the vertical field of view to 1–178°. Only one enabled pack may set each view. These settings preserve the game's tracking and transitions. A per-pitch camera takes precedence during ordinary play.

### Python API

With `tools` on the module path, import `sdk_stadium`. The generated script sets this up. All positions are in metres.

| Operation | Usage |
|---|---|
| Start a scene | `s = Scene()` compensates for the game's x reflection on export. Use `Scene(mirror_x=False)` for literal GLB coordinates. `load(path)` defaults to literal coordinates. |
| Add geometry | `mat = s.material(name, pil_image)`, then `s.quad(mat, origin, right_vector, up_vector)`, `s.box(mat, low, high)`, `s.poly(mat, points, uv)` for convex polygons or `s.mesh(mat, points, uv, triangles, colours)` for indexed geometry. |
| Mark a pitch | `s.markings(mat, goals=True)` draws the boundaries, halfway stripe and goals. |
| Light a surface | Append `Light(position, rgb, power, reach=30)` to `world.lights` on a `World()`. Register shadow boxes with `world.occluder(low, high)`. Pass `world=world, div=(8, 4)` to a quad for a grid of vertex colours. Use an integer subdivision for a box. |
| Bake a picture | `to_image(bake(world, albedo, origin, right_vector, up_vector))` takes an H×W×3 float array with colours in 0..1. Use the same vectors for the quad. |
| Move a part | Draw on `s.mover("sign")` at its first waypoint. Use `s.path(points)` to convert waypoints for [content.json movers](sdk.md#moving-parts). Imported nodes named `mover:sign` retain the group. Supply the route in the exported GLB's axes. |
| Set a view | `s.camera("Stand", (0, 7, 12), (0, 0, 0), fov=55)` and `preview(s, camera="Stand")`. For an overhead shot pass `up=(0, 0, -1)` to `s.camera`. |
| Inspect and save | `s.stats()` estimates usage. `preview(s, eye, target, size=(960, 540), fov=60)` returns a Pillow image in authored coordinates. `s.save(path)` writes a self-contained GLB. The CLI preview uses the saved GLB's axes. |

Offline previews approximate perspective, depth, cutouts and vertex colours. The game also quantizes pictures and applies its own camera settings. Check the converted pack for triangle count, picture count, texture bytes and archive bytes relative to the base venue. Budget warnings are estimates. Reduce texture dimensions or simplify distant geometry first.

## Verify the match

`shot` saves `scenario.json` with absolute `FRAME:BUTTON:LENGTH` inputs in `press` and the first regular capture frame in `start`. The built-in routes set `skip_intro` to true to skip the opening movies. Older scripts without this boolean keep the movies and their original frame numbers. Replay or edit that file for different menu paths. Use a fresh output directory for each run.

```sh
./restreet sdk shot "$work/visitors" "$work/heights" --scenario "$work/run/scenario.json" \
    --out "$work/replay" --stadium heights --picker --frames 1300 --renderer gpu
```

A successful run requires a clean engine exit, the requested frame limit, a final PNG and match mode. A requested stadium must also have its archive read. Inspect `proof` in `result.json` and read `game.log` if a condition fails. Check the **team visually**. The standard script navigates to the requested team in the merged order. A custom scenario supplies its own team inputs, so omit `--team`.

Use `--picker --stadium heights` for the real Friendly menu. With `--picker`, both built-in and replayed routes start on venue ID 0 (Amsterdam). The built-in route follows the unlocked venues first and verifies the selected ID. Choose a venue unlocked on a fresh card. It captures the lineup and the picker as well as gameplay. Friendly can choose starters by rating. A custom scenario must supply its own venue navigation.

Without `--picker`, `--stadium` forces the requested archive during Play Now. This is useful for a quick visual check or testing a replacement for a locked venue. A forced run alone cannot verify the picker. Keep captures, layers and states local.

## Maintain a generated HD pack

Run `./restreet sdk tidy-textures MOD` to list unused pictures matching the HD generator's naming pattern. Review the list, especially if you also paint pictures by hand. Add `--apply` to move those files into a unique backup directory alongside `textures/`. The JSON report gives its path. Move files back into `textures/` to undo. This command requires matching `sources.json` and `textures_index.tsv` records. A successful HD rebuild backs up obsolete pictures from the previous generation automatically.

## Share a pack

Review every file you have rights to distribute. New templates create `distribution.json`. For an older mod, add explicit relative paths for the modes you want. For example, the stadium can ship as ready art or as a script that regenerates it locally.

```json
{
  "ready": ["mod.json", "content.json", "README.md", "models/stadium.glb", "preview.png"],
  "source": ["mod.json", "content.json", "README.md", "make.py"]
}
```

```sh
./restreet sdk pack "$work/heights" --dry-run
./restreet sdk pack "$work/heights" --out "$work/heights.zip"
./restreet sdk pack "$work/heights" --source --out "$work/heights-source.zip"
```

Inspect the JSON file list and warnings before publishing. Ready mode validates a staged copy containing exactly the listed files. Text-only source mode allows missing generated assets. Include rebuild instructions in the README. Both modes reject hidden files, links and unsafe paths. The packer checks for known unchanged game files and exported images. It cannot determine rights to edited art or embedded textures. Keep disc-derived materials local and document how to regenerate them. Neither pack validation nor installation runs build scripts.
