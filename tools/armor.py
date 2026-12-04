import struct
import zlib
from zipfile import ZipFile

import oead

ARMOR = [f"Armor_061_{piece}" for piece in ("Head", "Upper", "Lower")]


def sarc(data):
    return oead.Sarc(oead.yaz0.decompress(data) if data.startswith(b"Yaz0") else data)


FLAGS = {
    "Head": ("AttackUp", "EnableSpinAttack", "armorEffectEnableSpinAttack"),
    "Upper": ("ResistAncient", "EnableClimbWaterfall", "armorEffectEnableClimbWaterfall"),
    "Lower": ("Quietness", "AncientPowUp", "armorEffectAncientPowUp"),
}
INFO = "Actor/ActorInfo.product.sbyml"
RSTB = "System/Resource/ResourceSizeTable.product.srsizetable"


def get_inner(pack):
    return {item.name: bytes(item.data) for item in pack.get_files()}


def expand_resource_sizes(result, stock):
    original = bytes(oead.yaz0.decompress((stock / RSTB).read_bytes()))
    table = bytearray(original)
    magic, count, _ = struct.unpack_from("<4sII", table)
    if magic != b"RSTB":
        raise ValueError("Expected Switch resource size table")
    offset_by_crc = {
        struct.unpack_from("<I", table, offset)[0]: offset + 4
        for offset in range(12, 12 + count * 8, 8)
    }
    for path, data in result.items():
        if not path.endswith(".sbactorpack"):
            continue
        resource_name = path.replace(".sbactorpack", ".bactorpack")
        offset = offset_by_crc[zlib.crc32(resource_name.encode())]
        size = struct.unpack_from("<I", table, offset)[0]
        old = struct.unpack_from(">I", (stock / path).read_bytes(), 4)[0]
        new = struct.unpack_from(">I", data, 4)[0]
        old_aligned = (old + 31) & ~31
        new_aligned = (new + 31) & ~31
        if size < old_aligned:
            raise ValueError(f"Unexpected stock resource allocation for {path}")
        if new_aligned > old_aligned:
            struct.pack_into("<I", table, offset, size + new_aligned - old_aligned)
    if original != table:
        packed = bytes(oead.yaz0.compress(table))
        if bytes(oead.yaz0.decompress(packed)) != table:
            raise ValueError("Could not validate the resource size table")
        result[RSTB] = packed


def build(dump, archive, output):
    result = {}
    with ZipFile(archive) as original:
        for actor in ARMOR:
            actor_path = f"Actor/Pack/{actor}.sbactorpack"
            params = f"Actor/GeneralParamList/{actor}.bgparamlist"
            stock = sarc((dump / actor_path).read_bytes())
            source = sarc(original.read(f"content/{actor_path}"))
            before = get_inner(stock)
            source_params = bytes(source.get_file(params).data)
            stock_params = oead.aamp.ParameterIO.from_binary(before[params])
            mod_params = oead.aamp.ParameterIO.from_binary(source_params)
            _, flag, _ = FLAGS[actor.rsplit("_", 1)[1]]
            changes = {"ArmorEffect": ("EffectType", "EffectLevel", flag), "SeriesArmor": ("SeriesType",)}
            for group, keys in changes.items():
                for key in keys:
                    stock_params.objects[group].params[key] = mod_params.objects[group].params[key]
            modified_params = bytes(stock_params.to_binary())
            reparsed = oead.aamp.ParameterIO.from_binary(modified_params)
            if reparsed.to_text() != mod_params.to_text():
                raise ValueError(f"Unexpected platform differences in {actor} parameters")
            writer = oead.SarcWriter.from_sarc(stock)
            writer.files[params] = modified_params
            _, written = writer.write()
            packed = bytes(oead.yaz0.compress(written))
            after = get_inner(sarc(packed))
            if after.keys() != before.keys() or [key for key in before if before[key] != after[key]] != [params]:
                raise ValueError(f"Only the intended armor parameters may differ in {actor}")
            result[actor_path] = packed

        stock_info_bytes = bytes(oead.yaz0.decompress((dump / INFO).read_bytes()))
        if stock_info_bytes[:2] != b"YB":
            raise ValueError("Expected Switch ActorInfo in little-endian format")
        stock_info = oead.byml.from_binary(stock_info_bytes)
        source_info = oead.byml.from_binary(oead.yaz0.decompress(original.read(f"content/{INFO}")))
        effects = {entry["name"]: entry for entry in source_info["Actors"] if entry["name"] in ARMOR}
        selected = set()
        for entry in stock_info["Actors"]:
            actor = entry["name"]
            if actor in ARMOR:
                _, _, flag = FLAGS[actor.rsplit("_", 1)[1]]
                for key in ("armorEffectEffectType", "armorEffectEffectLevel", flag, "seriesArmorSeriesType"):
                    entry[key] = effects[actor][key]
                selected.add(actor)
        if selected != set(ARMOR):
            raise ValueError("Expected three armor records")
        actor_info = bytes(oead.byml.to_binary(stock_info, big_endian=False, version=2))
        if len(actor_info) != len(stock_info_bytes):
            raise ValueError(f"ActorInfo size changed: stock {len(stock_info_bytes)}, modified {len(actor_info)}")
        checked_info = oead.byml.from_binary(actor_info)
        if oead.byml.to_text(checked_info) != oead.byml.to_text(stock_info):
            raise ValueError("ActorInfo did not round-trip")
        result[INFO] = bytes(oead.yaz0.compress(actor_info))

    expand_resource_sizes(result, dump)
    for name, data in result.items():
        file = output / name
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("xb") as handle:
            handle.write(data)
        if file.read_bytes() != data:
            raise ValueError(f"Readback failed for {name}")
    print(f"Verified {len(result)} True Wild Set files.")
