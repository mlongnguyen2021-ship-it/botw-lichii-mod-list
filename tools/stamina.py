import difflib
from pathlib import Path

import oead


PACK = Path("Pack/TitleBG.pack")
PLAYER = "Actor/Pack/GameROMPlayer.sbactorpack"
PROGRAM = "Actor/AIProgram/Player_Link.baiprog"
ACTIONS = {
    140: ("PlayerActionClimb", "StaminaDownTriggerJump", 310.0),
    47: ("PlayerSwimDash", "EnergyDash", 125.0),
    35: ("PlayerParashawlGlide", "EnergyGlide", 28.0),
}


def member(archive, name):
    file = archive.get_file(name)
    if file is None:
        raise ValueError(f"Missing archive member: {name}")
    return bytes(file.data)


def replace_member(raw, name, data):
    source = oead.Sarc(raw)
    writer = oead.SarcWriter.from_sarc(source)
    writer.files[name] = data
    _, written = writer.write()
    written = bytes(written)
    checked = oead.Sarc(written)
    source_names = {file.name for file in source.get_files()}
    if {file.name for file in checked.get_files()} != source_names:
        raise ValueError("Archive member list changed")
    for path in source_names:
        expected = data if path == name else member(source, path)
        if member(checked, path) != expected:
            raise ValueError(f"Archive verification failed for {path}")
    return written


def reduce_action_costs(raw, divisor):
    program = oead.aamp.ParameterIO.from_binary(raw)
    before = program.to_text()
    actions = program.lists["Action"].lists
    for index, (name, parameter, original) in ACTIONS.items():
        action = actions[f"Action_{index}"]
        params = action.objects["SInst"].params
        if str(action.objects["Def"].params["ClassName"].v) != name or params[parameter].v != original:
            raise ValueError(f"Unexpected stock action or parameter for {name}")
        params[parameter] = oead.aamp.Parameter(original / divisor)
    written = bytes(program.to_binary())
    after = oead.aamp.ParameterIO.from_binary(written).to_text()
    difference = [
        line.strip() for line in difflib.Differ().compare(before.splitlines(), after.splitlines())
        if line.startswith(("+ ", "- "))
    ]
    expected = {
        f"{sign} {parameter}: {value}"
        for _, parameter, original in ACTIONS.values()
        for sign, value in (("-", original), ("+", original / divisor))
    }
    normalized = {sign + " " + change.strip() for sign, change in (line.split(" ", 1) for line in difference)}
    if normalized != expected or len(difference) != len(expected):
        raise ValueError("Unintended AI parameter changes")
    for name, parameter, original in ACTIONS.values():
        print(f"{name} {parameter}: {original} -> {original / divisor}")
    return written


def build(dump, divisor, output):
    title_pack = (dump / PACK).read_bytes()
    compressed_player = member(oead.Sarc(title_pack), PLAYER)
    player = bytes(oead.yaz0.decompress(compressed_player))
    original_program = member(oead.Sarc(player), PROGRAM)
    updated_program = reduce_action_costs(original_program, divisor)
    updated_player = replace_member(player, PROGRAM, updated_program)
    if (len(updated_player) + 31) // 32 > (len(player) + 31) // 32:
        raise ValueError(f"Player pack needs a larger resource allocation: {len(player)} -> {len(updated_player)}")
    compressed_update = bytes(oead.yaz0.compress(updated_player))
    updated_title = replace_member(title_pack, PLAYER, compressed_update)
    load_check = member(oead.Sarc(updated_title), PLAYER)
    if bytes(oead.yaz0.decompress(load_check)) != updated_player:
        raise ValueError("Could not read back the player pack")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("xb") as handle:
        handle.write(updated_title)
    if output.read_bytes() != updated_title:
        raise ValueError("Staged mod could not be verified")
    print(f"Built and verified the {100 / divisor:g}% stamina pack.")

