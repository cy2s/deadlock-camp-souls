"""Build the coordinate hover preview from the installed game's compiled minimap."""

import argparse
from io import BytesIO
import json
from pathlib import Path
import struct
import xml.etree.ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

import keyvalues3

from build import ROOT, READOUT_ICON_DIR, compile_panorama, make_readouts, pack_vpk


LAYOUT = "panorama/layout/hud_minimap.vxml_c"
STYLE = "panorama/styles/camp_souls.vcss"
SCRIPT = "panorama/scripts/camp_souls.vts"


def read_vpk_resource(index: Path, wanted: str) -> bytes:
    with index.open("rb") as stream:
        magic, version, tree_size = struct.unpack("<III", stream.read(12))
        if magic != 0x55AA1234 or version not in (1, 2):
            raise ValueError(f"Unsupported VPK index: {index}")
        if version == 2:
            stream.read(16)
        tree = stream.read(tree_size)
        data_start = stream.tell()

    cursor = 0

    def read_string() -> str:
        nonlocal cursor
        end = tree.index(0, cursor)
        value = tree[cursor:end].decode("utf-8")
        cursor = end + 1
        return value

    while extension := read_string():
        while directory := read_string():
            while name := read_string():
                _, preload, archive, offset, size, terminator = struct.unpack_from("<IHHIIH", tree, cursor)
                if terminator != 0xFFFF:
                    raise ValueError("Invalid VPK directory record")
                cursor += 18
                prefix = tree[cursor:cursor + preload]
                cursor += preload
                if f"{directory}/{name}.{extension}" != wanted:
                    continue
                if archive == 0x7FFF:
                    shard = index
                    offset += data_start
                else:
                    stem = index.name.removesuffix("_dir.vpk")
                    shard = index.with_name(f"{stem}_{archive:03}.vpk")
                with shard.open("rb") as stream:
                    stream.seek(offset)
                    data = stream.read(size)
                if len(data) != size:
                    raise ValueError(f"Truncated resource: {wanted}")
                return prefix + data
    raise ValueError(f"Resource not found: {wanted}")


def read_resource(data: bytes) -> tuple[int, dict[str, bytes]]:
    size, header_version, version, table, count = struct.unpack_from("<IHHII", data)
    if header_version != 12 or size != len(data):
        raise ValueError("Unsupported Source 2 resource header")
    sections = {}
    for i in range(count):
        entry = 8 + table + i * 12
        tag, offset, length = struct.unpack_from("<4sII", data, entry)
        start = entry + 4 + offset
        sections[tag.decode("ascii")] = data[start:start + length]
    return version, sections


def write_resource(version: int, sections: dict[str, bytes]) -> bytes:
    index = bytearray()
    contents = bytearray()
    start = 16 + 12 * len(sections)
    for tag, data in sections.items():
        contents.extend(bytes((-(start + len(contents))) % 8))
        position = start + len(contents)
        index.extend(struct.pack("<4sII", tag.encode("ascii"), position - (20 + len(index)), len(data)))
        contents.extend(data)
    return struct.pack("<IHHII", start + len(contents), 12, version, 8, len(sections)) + index + contents


def write_layout_kv3(root: dict) -> bytes:
    """Serialize the string, int32, array, and object fields used by Panorama's LaCo."""
    strings = {}
    integers = []
    member_counts = []
    types = bytearray()
    arrays = 0

    def intern(value: str) -> int:
        return strings.setdefault(value, len(strings))

    def emit(value) -> None:
        nonlocal arrays
        if type(value) is dict:
            types.append(9)
            member_counts.append(len(value))
            for key, item in value.items():
                integers.append(intern(key))
                emit(item)
        elif type(value) is list:
            types.append(8)
            arrays += 1
            integers.append(len(value))
            for item in value:
                emit(item)
        elif type(value) is str:
            types.append(6)
            integers.append(intern(value))
        elif type(value) is int:
            types.append(11)
            integers.append(value)
        else:
            raise TypeError(f"Unsupported Panorama AST value: {type(value).__name__}")

    def pack_ints(values):
        return struct.pack(f"<{len(values)}i", *values)

    emit(root)
    string_bytes = b"".join(s.encode("utf-8") + b"\0" for s in strings)
    buffer0 = string_bytes + bytes((-len(string_bytes)) % 4) + pack_ints([len(strings)])
    buffer1 = pack_ints(member_counts) + pack_ints(integers) + types + bytes.fromhex("00ddeeff")
    total = len(buffer0) + len(buffer1)
    # KV3 v5, generic format, uncompressed. The first buffer holds the string table;
    # the second holds object sizes, integers, and the node-type stream.
    header = (
        bytes.fromhex("0533564b7c161274e9069846aff2e63eb59037e7")
        + struct.pack("<IHHIII", 0, 0, 0, len(string_bytes), 1, 0)
        + struct.pack("<IHHIIIIII", len(types), len(member_counts), arrays, total, total, 0, 0, 0, 0)
        + struct.pack("<12I", len(buffer0), 0, len(buffer1), 0, 0, 0, len(integers), 0, 0, len(member_counts), arrays, 0)
    )
    encoded = header + buffer0 + buffer1
    if keyvalues3.read(BytesIO(encoded)).value != root:
        raise ValueError("Generated layout failed the KV3 round trip")
    return encoded


def reference(name: str) -> dict:
    return {"eType": "REFERENCE_COMPILED", "name": name.removeprefix("s2r://")}


def include(path: str) -> dict:
    return {"eType": "INCLUDE", "child": reference(path), "sourceLineColumn": [1, 1]}


def panel_node(element: ET.Element) -> dict:
    attrs = []
    for key, value in element.attrib.items():
        child = reference(value) if value.startswith("s2r://") else {"eType": "PANEL_ATTRIBUTE_VALUE", "name": value}
        attrs.append({"eType": "PANEL_ATTRIBUTE", "name": key, "child": child})
    children = attrs + [panel_node(child) for child in element]
    node = {"eType": "PANEL", "name": element.tag, "sourceLineColumn": [1, 1]}
    if len(children) == 1:
        node["child"] = children[0]
    elif children:
        node["vecChildren"] = children
    return node


def hover_panel(camps: list[dict]) -> ET.Element:
    layer = ET.Element("Panel", {"id": "CampSoulTotals", "hittest": "false", "hittestchildren": "true"})
    for camp in camps:
        x, y = camp["x"], camp["y"]
        clearance = min(
            max(abs(x - other["x"]), abs(y - other["y"]))
            for other in camps if camp["id"] != other["id"]
        )
        size = min(0.038, clearance * 0.90)
        ET.SubElement(layer, "Panel", {
            "id": camp["id"], "class": "CampHoverTarget",
            "hittest": "true", "hittestchildren": "false",
            "focusonmousedown": "false", "focusonhover": "false",
            "style": f"position: {(x-size/2)*100:.5f}% {(y-size/2)*100:.5f}% 0px; width: {size*100:.5f}%; height: {size*100:.5f}%;",
        })
    card = ET.SubElement(layer, "Panel", {
        "id": "CampHoverTooltip", "hittest": "false", "hittestchildren": "false",
    })
    for name in ("CampHoverName", "CampHoverValue"):
        ET.SubElement(card, "Label", {"id": name, "hittest": "false"})
    return layer


def compiled_layout(stock: bytes, camps: list[dict]) -> bytes:
    version, blocks = read_resource(stock)
    ast = keyvalues3.read(BytesIO(blocks["LaCo"])).value
    root = ast["m_AST"]["m_pRoot"]["vecChildren"]
    styles = next(node for node in root if node["eType"] == "STYLES")
    styles["vecChildren"].append(include(STYLE))
    script = next((node for node in root if node["eType"] == "SCRIPTS"), None)
    if script is None:
        root.insert(root.index(styles) + 1, {
            "eType": "SCRIPTS", "child": include(SCRIPT), "sourceLineColumn": [1, 1],
        })
    else:
        children = script.pop("child", None)
        if children is not None:
            script["vecChildren"] = [children]
        script.setdefault("vecChildren", []).append(include(SCRIPT))
    minimap = next(node for node in root if node["eType"] == "PANEL" and node["name"] == "Panel")
    if not any(
        node.get("name") == "class" and node.get("child", {}).get("name") == "HudMinimap"
        for node in minimap["vecChildren"]
    ):
        raise ValueError("The stock HudMinimap layout has changed")
    minimap["vecChildren"].extend((panel_node(hover_panel(camps)), panel_node(make_readouts())))
    blocks["LaCo"] = write_layout_kv3(ast)
    return write_resource(version, blocks)


def build_hover(game_vpk: Path, output_dir: Path) -> None:
    camps = json.loads((ROOT / "camps.json").read_text(encoding="utf-8"))
    script = (ROOT / "camp_souls_hover.js").read_text(encoding="utf-8")
    camp_data = [{key: camp[key] for key in ("id", "name", "counts")} for camp in camps]
    script = script.replace("/* CAMP_DATA */ []", json.dumps(camp_data, separators=(",", ":"), ensure_ascii=False), 1)
    script = script.replace(
        "    $.Schedule(0, refresh);",
        '    $.Msg("[Camp Souls] Tab HUD loaded");\n    $.Schedule(0, refresh);',
        1,
    )
    resources = {
        LAYOUT: compiled_layout(read_vpk_resource(game_vpk, LAYOUT), camps),
        STYLE + "_c": compile_panorama((ROOT / "camp_souls_hover.css").read_text(encoding="utf-8")),
        SCRIPT + "_c": write_resource(2, {
            "DATA": script.encode("utf-8"),
            "STAT": write_layout_kv3({"publicMethods": []}),
        }),
    }
    for icon in ("trooper", "crate"):
        svg = (ROOT / "icons" / "hover" / f"{icon}.svg").read_text(encoding="utf-8")
        resource = compile_panorama(svg, version=2)
        resources[f"{READOUT_ICON_DIR}/{icon}.vsvg_c"] = write_resource(2, read_resource(resource)[1])
    archive = pack_vpk(resources)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "pak99_dir.vpk").write_bytes(archive)
    package = output_dir / "midtown-camp-souls-coordinate-hover-preview.zip"
    with ZipFile(package, "w", compression=ZIP_DEFLATED) as output:
        output.writestr("pak99_dir.vpk", archive)
    print(f"{package} ({len(camps)} camp points)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-vpk", required=True, type=Path, help="Installed Deadlock game/citadel/pak01_dir.vpk")
    parser.add_argument("--output-dir", default=ROOT / "dist" / "coordinate-hover", type=Path)
    args = parser.parse_args()
    build_hover(args.game_vpk, args.output_dir)
