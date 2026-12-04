from difflib import unified_diff
import hashlib
import re
import struct
from pathlib import Path
from zlib import crc32

import oead

from stamina import member, replace_member


ACTOR_INFO = Path("Actor/ActorInfo.product.sbyml")
SIZE_TABLE = Path("System/Resource/ResourceSizeTable.product.srsizetable")
WEAPONS = re.compile(r"Weapon_(Sword|Lsword|Spear|Bow)_\d{3}$")
BONUS = ("SharpWeaponAddLifeMin", "SharpWeaponAddLifeMax", "PoweredSharpAddLifeMin", "PoweredSharpAddLifeMax")


def unpack(data):
    return bytes(oead.yaz0.decompress(data))


def compress(data):
    result = bytes(oead.yaz0.compress(data))
    if unpack(result) != data:
        raise ValueError("Yaz0 round-trip failed")
    return result


def round_up(size):
    return (size + 31) & ~31


def adjust_sizes(raw_table, growth):
    table = bytearray(raw_table)
    magic, count, _ = struct.unpack_from("<4sII", table)
    if magic != b"RSTB":
        raise ValueError("Invalid resource size table")
    by_crc = {struct.unpack_from("<I", table, i)[0]: i + 4 for i in range(12, 12 + count * 8, 8)}
    changed = 0
    for name, (before, after) in growth.items():
        increment = round_up(after) - round_up(before)
        if increment <= 0:
            continue
        entry = by_crc.get(crc32(name.encode()))
        if entry is None:
            raise ValueError(f"Missing resource allocation for {name}")
        value = struct.unpack_from("<I", table, entry)[0]
        if value < round_up(before):
            raise ValueError(f"Stock allocation too small for {name}")
        struct.pack_into("<I", table, entry, value + increment)
        changed += 1
    return bytes(table), changed


def patch_actor(player_pack, parameter, info):
    before = member(oead.Sarc(player_pack), parameter)
    params = oead.aamp.ParameterIO.from_binary(before)
    general = params.objects["General"].params
    old_life = general["Life"].v
    if type(old_life) is not int or old_life <= 0 or int(info["generalLife"]) != old_life:
        raise ValueError(f"Unexpected durability for {parameter}")
    edits = [("General", "Life", "generalLife", old_life)]
    if "WeaponCommon" in params.objects:
        weapon = params.objects["WeaponCommon"].params
        for field in BONUS:
            if field in weapon and weapon[field].v:
                key = "weaponCommon" + field
                old = weapon[field].v
                if key in info and int(info[key]) != old:
                    raise ValueError(f"Unexpected bonus data for {parameter}")
                edits.append(("WeaponCommon", field, key, old))
    for group, field, key, old in edits:
        params.objects[group].params[field] = oead.aamp.Parameter(oead.S32(old * 4))
        if key in info:
            info[key] = oead.S32(old * 4)
    after = bytes(params.to_binary())
    verified = oead.aamp.ParameterIO.from_binary(after)
    for group, field, _, old in edits:
        if verified.objects[group].params[field].v != old * 4:
            raise ValueError(f"Could not verify {field} in {parameter}")
        verified.objects[group].params[field] = oead.aamp.Parameter(oead.S32(old))
    restored_text = verified.to_text()
    stock_text = oead.aamp.ParameterIO.from_binary(before).to_text()
    if restored_text != stock_text:
        difference = list(unified_diff(stock_text.splitlines(), restored_text.splitlines(), n=0))
        raise ValueError(f"Non-durability parameter changed in {parameter}: {difference[:14]}")
    return replace_member(player_pack, parameter, after), (len(before), len(after)), old_life


def build(dump, armor, output):
    donor_info = unpack((armor / ACTOR_INFO).read_bytes())
    data = oead.byml.from_binary(donor_info)
    if donor_info[:2] != b"YB":
        raise ValueError("Expected the Switch ActorInfo table")
    result = {}
    growth = {}
    count_by_kind = {}
    old_values = {}
    dummy_actors = set()
    for actor in data["Actors"]:
        name = actor["name"]
        match = WEAPONS.fullmatch(name)
        if match is None:
            continue
        path = Path("Actor/Pack") / f"{name}.sbactorpack"
        original = unpack((dump / path).read_bytes())
        archive = oead.Sarc(original)
        link = oead.aamp.ParameterIO.from_binary(member(archive, f"Actor/ActorLink/{name}.bxml"))
        parameter_user = str(link.objects["LinkTarget"].params["GParamUser"].v)
        if parameter_user == "Dummy":
            dummy_actors.add(name)
            continue
        param = f"Actor/GeneralParamList/{parameter_user}.bgparamlist"
        changed, sizes, old_life = patch_actor(original, param, actor)
        if param not in growth or round_up(sizes[1]) - round_up(sizes[0]) > round_up(growth[param][1]) - round_up(growth[param][0]):
            growth[param] = sizes
        growth[path.as_posix().replace(".sbactorpack", ".bactorpack")] = (len(original), len(changed))
        result[path] = compress(changed)
        kind = match[1]
        count_by_kind[kind] = count_by_kind.get(kind, 0) + 1
        old_values[name] = old_life
    if count_by_kind != {"Bow": 27, "Sword": 52, "Lsword": 41, "Spear": 39} or len(dummy_actors) != 5:
        raise ValueError(f"Unexpected Switch 1.9.0 weapon inventory: {count_by_kind}")
    info_output = bytes(oead.byml.to_binary(data, big_endian=False, version=2))
    checked_info = oead.byml.from_binary(info_output)
    if len(info_output) != len(donor_info):
        raise ValueError("ActorInfo allocation changed")
    for actor in checked_info["Actors"]:
        name = actor["name"]
        if name in old_values and int(actor["generalLife"]) != old_values[name] * 4:
            raise ValueError(f"Incorrect ActorInfo durability for {name}")
        if name.startswith("Armor_061_") and actor.get("seriesArmorSeriesType") != "Ancient":
            raise ValueError("True Wild Set metadata was not retained")
    if oead.byml.to_text(checked_info) != oead.byml.to_text(data):
        raise ValueError("ActorInfo changed during serialization")
    result[ACTOR_INFO] = compress(info_output)
    armor_table = armor / SIZE_TABLE
    size_table = armor_table if armor_table.is_file() else dump / SIZE_TABLE
    table, allocation_changes = adjust_sizes(unpack(size_table.read_bytes()), growth)
    result[SIZE_TABLE] = compress(table)
    for name, payload in result.items():
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as handle:
            handle.write(payload)
        if hashlib.sha256(target.read_bytes()).digest() != hashlib.sha256(payload).digest():
            raise ValueError(f"Staged copy differs for {name}")
    print(f"Verified {sum(count_by_kind.values())} weapons and {allocation_changes} resource size changes.")
