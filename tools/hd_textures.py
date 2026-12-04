"""Stage the HD texture overlay without carrying over 1.6.0 game data."""

from collections import Counter
from shutil import copyfileobj
from pathlib import Path
from struct import iter_unpack, pack, unpack_from
from zlib import crc32

import oead

from stamina import PLAYER, member


TABLE = "System/Resource/ResourceSizeTable.product.srsizetable"
TEXTURE_SUFFIXES = {".sbfres", ".bfres", ".sbfarc", ".bfarc", ".bntx", ".sbntx", ".bflim", ".dds"}


def read_table(path):
    data = path.read_bytes()
    if data.startswith(b"Yaz0"):
        data = bytes(oead.yaz0.decompress(data))
    magic, hashes, names = unpack_from("<4sII", data)
    start = 12 + hashes * 8
    if magic != b"RSTB" or len(data) != start + names * 132:
        raise ValueError(f"Invalid Switch resource size table: {path}")
    crc_rows = dict(iter_unpack("<II", data[12:start]))
    name_rows = dict(iter_unpack("<128sI", data[start:]))
    if len(crc_rows) != hashes or len(name_rows) != names:
        raise ValueError("Resource size table contained duplicate keys")
    return crc_rows, name_rows


def canonical(path):
    prefix, dot, ext = path.rpartition(".")
    return prefix + dot + ext[1:] if ext.startswith("s") and ext != "sarc" else path


def texture_member(path):
    suffix = Path(path).suffix.lower()
    return suffix in TEXTURE_SUFFIXES and (suffix not in {".sbfres", ".bfres"} or ".Tex" in path)


def merge_pack(stock, hd, dest, movement):
    base = oead.Sarc(stock.read_bytes())
    source = oead.Sarc(hd.read_bytes())
    writer = oead.SarcWriter.from_sarc(base)
    names = {file.name for file in base.get_files()}
    edits = {file.name for file in source.get_files() if file.name in names and texture_member(file.name)}
    used = set(edits)
    for name in edits:
        writer.files[name] = member(source, name)
    if movement is not None:
        writer.files[PLAYER] = member(oead.Sarc(movement.read_bytes()), PLAYER)
        edits.add(PLAYER)
    if not edits:
        return used
    _, result = writer.write()
    checked = oead.Sarc(result)
    if {file.name for file in checked.get_files()} != names:
        raise ValueError(f"Pack member list changed: {stock.name}")
    for name in names - edits:
        if member(base, name) != member(checked, name):
            raise ValueError(f"Unexpected change in {stock.name}: {name}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("xb") as stream:
        stream.write(result)
    print(f"Merged {len(used)} texture entries in {stock.name}", flush=True)
    return used


def merge_table(stock, hd, dest, touched, other):
    base_crc, base_names = read_table(stock)
    hd_crc, hd_names = read_table(hd)
    for path in other:
        other_crc, other_names = read_table(path)
        for key, size in other_crc.items():
            base_crc[key] = max(base_crc.get(key, 0), size)
        for key, size in other_names.items():
            base_names[key] = max(base_names.get(key, 0), size)
    for path in touched:
        name = canonical(path).encode()
        crc = crc32(name)
        if len(name) < 128 and name.ljust(128, b"\0") in hd_names:
            key = name.ljust(128, b"\0")
            base_names[key] = max(base_names.get(key, 0), hd_names[key])
        elif crc in hd_crc:
            base_crc[crc] = max(base_crc.get(crc, 0), hd_crc[crc])
    result = bytearray(pack("<4sII", b"RSTB", len(base_crc), len(base_names)))
    for key, size in sorted(base_crc.items()):
        result.extend(pack("<II", key, size))
    for name, size in sorted(base_names.items()):
        result.extend(pack("<128sI", name, size))
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("xb") as stream:
        stream.write(oead.yaz0.compress(result))
    if read_table(dest) != (base_crc, base_names):
        raise ValueError("The merged resource size table failed readback")


def stage(source, stock, output, movement, other_table):
    touched = set()
    folders = Counter()
    missing = Counter()
    for path in source.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(source)
        dest = output / rel
        if rel.parts[0] == "Pack":
            if (stock / rel).is_file() and path.suffix == ".pack":
                changed = merge_pack(stock / rel, path, dest, movement if rel.name == "TitleBG.pack" else None)
                touched.update(changed)
                if dest.exists():
                    touched.add(rel.as_posix())
                    folders["Pack"] += 1
            continue
        if rel.parts[0] not in {"Font", "Model", "Terrain", "UI"}:
            continue
        if not (stock / rel).is_file():
            missing[rel.parts[0]] += 1
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        with path.open("rb") as source_file, dest.open("xb") as output_file:
            copyfileobj(source_file, output_file)
        touched.add(rel.as_posix())
        folders[rel.parts[0]] += 1
    if not folders["Model"] or not (output / "Pack/TitleBG.pack").exists():
        raise ValueError("Expected the HD model textures and merged title archive")
    merge_table(stock / TABLE, source / TABLE, output / TABLE, touched, other_table)
    print("Staged loose archives and rebuilt packs:", dict(folders))
    print("Source paths absent in 1.9.0:", dict(missing))

