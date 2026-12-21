"""Package both previews using the pinned XML and a compatible minimap texture table."""

import argparse
from io import BytesIO
import json
from urllib.request import urlopen
from pathlib import Path
import struct
import xml.etree.ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

import keyvalues3

from build import ROOT, READOUT_ICON_DIR, STOCK_LAYOUT_URL, compile_panorama, make_script, pack_vpk, patch_minimap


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
        if not value:
            child.pop("name")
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


def compiled_layout(template: bytes, layout: ET.Element) -> bytes:
    """Rebuild the entire layout AST. Reuse only compatible native resource metadata."""
    version, blocks = read_resource(template)
    textures = {img.get("src").removeprefix("s2r://") for img in layout.iter("Image")
                if img.get("src", "").endswith(".vtex")}
    if (len(textures) != struct.unpack_from("<H", blocks["DATA"], 4)[0]
            or any(name.encode() + b"\0" not in blocks["DATA"] for name in textures)):
        raise ValueError("Minimap textures changed. Supply the matching game's pak01_dir.vpk.")
    if [e.tag for e in layout] != ["styles", "scripts", "snippets", "Panel"]:
        raise ValueError("Unexpected minimap sections")
    styles, scripts, snippets, panel = layout
    if len(scripts) != 1 or any(len(s) != 1 for s in snippets):
        raise ValueError("Unexpected script or snippet structure")
    children = [
        {"eType": "STYLES", "vecChildren": [include(e.attrib["src"]) for e in styles]},
        {"eType": "SCRIPTS", "child": include(scripts[0].attrib["src"])},
        {"eType": "SNIPPETS", "vecChildren": [
            {"eType": "SNIPPET", "name": e.attrib["name"], "child": panel_node(e[0]),
             "sourceLineColumn": [1, 1]} for e in snippets
        ]},
        panel_node(panel),
    ]
    for node in children:
        node["sourceLineColumn"] = [1, 1]
    ast = {"eType": "ROOT", "vecChildren": children, "sourceLineColumn": [1, 1]}
    blocks["LaCo"] = write_layout_kv3({"m_AST": {"m_pRoot": ast}})
    return write_resource(version, blocks)


def package_variant(template: bytes, stock: str, output: Path, *, coordinate: bool) -> None:
    camps = json.loads((ROOT / "camps.json").read_text(encoding="utf-8"))
    script = make_script(camps, coordinate=coordinate)
    layout = ET.fromstring(patch_minimap(stock, camps))
    if coordinate:
        minimap = layout.find("./Panel[@class='HudMinimap']")
        minimap.remove(minimap.find("./Panel[@id='CampSoulTotals']"))
        minimap.insert(len(minimap) - 1, hover_panel(camps))
    css = "camp_souls_hover.css" if coordinate else "camp_souls.css"
    resources = {
        LAYOUT: compiled_layout(template, layout),
        STYLE + "_c": compile_panorama((ROOT / css).read_text(encoding="utf-8")),
        SCRIPT + "_c": write_resource(2, {
            "DATA": script.encode("utf-8"),
            "STAT": write_layout_kv3({"publicMethods": []}),
        }),
    }
    for icon in ("trooper", "crate"):
        svg = (ROOT / "icons" / "hover" / f"{icon}.svg").read_text(encoding="utf-8")
        resources[f"{READOUT_ICON_DIR}/{icon}.vsvg_c"] = compile_panorama(svg, version=2)
    variant = "coordinate-hover" if coordinate else "tab"
    output.mkdir(parents=True, exist_ok=True)
    package = output / f"midtown-camp-souls-6916-{variant}.zip"
    with ZipFile(package, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("pak99_dir.vpk", pack_vpk(resources))
    print(f"{package} ({len(camps)} camp points)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-vpk", required=True, type=Path, help="Deadlock pak01_dir.vpk or compatible preview VPK")
    parser.add_argument("--minimap-layout", type=Path, help="Decompiled build 6916 hud_minimap.xml")
    parser.add_argument("--output-dir", default=ROOT / "dist" / "v0.1.7-preview", type=Path)
    args = parser.parse_args()
    if args.minimap_layout:
        stock = args.minimap_layout.read_text(encoding="utf-8")
    else:
        with urlopen(STOCK_LAYOUT_URL, timeout=20) as response:
            stock = response.read().decode("utf-8")
    template = read_vpk_resource(args.game_vpk, LAYOUT)
    for coordinate in (False, True):
        package_variant(template, stock, args.output_dir, coordinate=coordinate)
