"""Build the Switch 1.9.0 overlay from local files."""

import argparse
from pathlib import Path
from shutil import copyfile, copytree
from tempfile import mkdtemp

import armor
import durability
import hd_textures
import stamina


def build(stock, original_armor, output, texture_source):
    stock = stock.resolve(strict=True)
    original_armor = original_armor.resolve(strict=True)
    if texture_source is not None:
        texture_source = texture_source.resolve(strict=True)
    output = output.resolve()
    for source in (stock, texture_source):
        if source is not None and (output.is_relative_to(source) or source.is_relative_to(output)):
            raise ValueError("The output and input directories must be separate")
    if output.exists():
        raise FileExistsError(f"Choose a new output directory: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)

    work = Path(mkdtemp(prefix="botw-build-", dir=output.parent))
    overlay = work / "overlay"
    romfs = overlay / "romfs"
    armor_romfs = work / "armor"
    weapon_romfs = work / "weapons"
    movement_pack = work / stamina.PACK
    armor.build(stock, original_armor, armor_romfs)
    durability.build(stock, armor_romfs, weapon_romfs)
    stamina.build(stock, 4, movement_pack)

    if texture_source is not None:
        hd_textures.stage(
            texture_source,
            stock,
            romfs,
            movement_pack,
            [weapon_romfs / durability.SIZE_TABLE],
        )
        patch = Path(__file__).with_name("hd-texture-memory-1.9.0.pchtxt")
        (overlay / "exefs").mkdir()
        copyfile(patch, overlay / "exefs" / patch.name)
    else:
        move_target = romfs / stamina.PACK
        move_target.parent.mkdir(parents=True)
        movement_pack.rename(move_target)
        table = romfs / durability.SIZE_TABLE
        table.parent.mkdir(parents=True)
        (weapon_romfs / durability.SIZE_TABLE).rename(table)

    actors = romfs / "Actor"
    copytree(weapon_romfs / "Actor", actors)
    for source in (armor_romfs / "Actor/Pack").glob("*.sbactorpack"):
        target = actors / "Pack" / source.name
        with source.open("rb") as source_file, target.open("xb") as target_file:
            target_file.write(source_file.read())
    overlay.rename(output)
    print(f"Built overlay at {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock", required=True, type=Path, help="Extracted Switch 1.9.0 romfs")
    parser.add_argument("--true-wild", required=True, type=Path, help="Original True Wild Set ZIP")
    parser.add_argument("--output", required=True, type=Path, help="New overlay directory")
    parser.add_argument("--hd", type=Path, help="RomFS subdirectory of the extracted HD Texture Pack")
    args = parser.parse_args()
    build(args.stock, args.true_wild, args.output, args.hd)
