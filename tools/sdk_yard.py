"""Rebuild this example pitch from scratch with python make.py --restreet PATH_TO_RESTREET2."""

from pathlib import Path


def build(path):
    import numpy as np
    from PIL import Image, ImageDraw
    from sdk_stadium import Light, Scene, World, bake, preview, to_image

    scene = Scene()
    lights = World(ambient=(0.24, 0.26, 0.35))
    # A cool floodlight and a warm one. Shadow boxes are separate from visible geometry.
    for side in (-1, 1):
        colour = (0.6, 0.85, 1) if side < 0 else (1, 0.68, 0.36)
        lights.lights.append(Light((side * 10, 8, 10.6), colour, 180, reach=30))
    lights.occluder((-5, 3, 10.2), (5, 4, 10.6))

    # Bake a unique ground texture. The dimensions are in metres, centred at midfield.
    rng = np.random.default_rng(42)
    concrete = rng.uniform(0.31, 0.42, (512, 1024, 1)) * np.array([0.85, 0.95, 1.0])
    ground = ((-20, 0, 11), (40, 0, 0), (0, 0, -22))
    floor = scene.material("ground", to_image(bake(lights, concrete, *ground)))
    scene.quad(floor, *ground, div=(8, 4))
    paint = scene.material("paint", Image.new("RGB", (16, 16), "#f4e3bf"))
    scene.markings(paint)

    # Repeating materials carry light at each vertex.
    tile = Image.new("RGB", (128, 64), "#a54f38")
    pen = ImageDraw.Draw(tile)
    for row in range(4):
        pen.line((0, row * 16, 128, row * 16), fill="#452f2f", width=2)
        for x in range(row % 2 * 16, 128, 32):
            pen.line((x, row * 16, x, row * 16 + 16), fill="#452f2f", width=2)
    brick = scene.material("brick", tile)
    steel = scene.material("steel", Image.new("RGB", (64, 64), "#35516a"))
    for side in (-1, 1):
        scene.box(brick, (-20, 0, side * 10.4 - 0.15), (20, 2, side * 10.4 + 0.15), scale=2, world=lights)
        # Keep the ends low so the camera can follow players along the goal line.
        scene.box(brick, (side * 19.7 - 0.15, 0, -10.4), (side * 19.7 + 0.15, 0.6, 10.4), scale=2, world=lights)
        scene.box(steel, (side * 5 - 0.08, 0, 10.34), (side * 5 + 0.08, 3.5, 10.5))
        x = side * 10
        scene.box(steel, (x - 0.1, 0, 10.8), (x + 0.1, 8, 11))
        scene.box(steel, (x - 1.6, 7.4, 10.7), (x + 1.6, 8.6, 11))
        for offset in (-1, 0, 1):
            scene.box(paint, (x + offset - 0.44, 7.5, 10.6), (x + offset + 0.44, 8.5, 10.7), light=1.5)
    # The side cameras look from negative Z: the stand, the lights and the sign are on the other side.
    for step in range(4):
        z = 11.4 + step * 1.4
        scene.box(steel, (-20, 0, z - 0.7), (20, 2.4 + step * 0.6, z + 0.7), world=lights)
    scene.box(steel, (-5, 3, 10.2), (5, 4, 10.6))
    scene.box(paint, (-4.8, 3.36, 10.18), (4.8, 3.52, 10.2))

    # One tiled window pattern for all the distant buildings.
    windows = Image.new("RGB", (128, 128), "#182239")
    pen = ImageDraw.Draw(windows)
    for y in range(0, 128, 16):
        for x in range(0, 128, 16):
            colour = rng.choice(["#263555", "#35466b", "#9ebadd", "#ffd9a1"], p=[0.6, 0.2, 0.1, 0.1])
            pen.rectangle((x + 3, y + 3, x + 12, y + 9), fill=str(colour))
    facade = scene.material("windows", windows)
    for side in (-1, 1):
        for i in range(-4, 5):
            for x, z in ((i * 13, side * 32), (side * 42, i * 13)):
                height = int(rng.integers(8, 26))
                scene.box(facade, (x - 6, 0, z - 6), (x + 6, height, z + 6), scale=16, light=0.78)
    path.parent.mkdir(parents=True, exist_ok=True)
    scene.camera("Corner", (10, 5, -7), (-6, 1, 2), fov=65)
    scene.camera("Overhead", (0, 25, 0), (0, 0, 0), up=(0, 0, -1))
    scene.save(path)
    preview(scene, camera="Corner", size=(512, 512)).save(path.parent.parent / "preview.png")
    return scene.stats()


if __name__ == "__main__":
    import argparse
    import json
    import sys

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restreet", type=Path, required=True)
    args = parser.parse_args()
    if Path(__file__).name == "sdk_yard.py":
        parser.error("Use ./restreet sdk new stadium NAME, then run that mod's make.py")
    sys.path.insert(0, str(args.restreet.resolve() / "tools"))
    try:
        print(json.dumps(build(Path(__file__).resolve().parent / "models/stadium.glb")))
    except ModuleNotFoundError as error:
        if error.name not in ("numpy", "PIL"):
            raise
        parser.exit(1, "make.py needs NumPy and Pillow: python3 -m pip install numpy pillow\n")
