// Run against the two scripts decompiled from the release VPKs (Tab, then coordinate hover).
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const camps = require("../camps.json");

function check(file, hover) {
    const panels = new Map();
    function panel(id) {
        if (!panels.has(id)) {
            const classes = new Set();
            panels.set(id, {
                id, visible: true, text: "", style: {},
                FindChildTraverse: panel,
                FindChildrenWithClassTraverse: () => [panel(id + "-label")],
                BHasClass: name => classes.has(name),
                SetHasClass: (name, on) => on ? classes.add(name) : classes.delete(name),
                SetPanelEvent(name, callback) { this[name] = callback; },
            });
        }
        return panels.get(id);
    }
    const map = panel("map");
    map.IsValid = () => true;
    map.GetParent = () => panel("Hud");
    map.SetHasClass("dl_midtown", true);
    map.SetHasClass("gScoreboardOpen", true);
    const marker = panel("marker");
    for (const name of ["map_button", "neutral"]) marker.SetHasClass(name, true);
    map.Children = () => [marker];
    let tick;
    vm.runInNewContext(fs.readFileSync(file, "utf8"), {
        $: {GetContextPanel: () => map, Schedule: (_, callback) => { tick = callback; }},
    });
    function time(text) {
        panel("GameTime").text = text;
        tick();
    }
    const reads = panel("MapSoulReadouts");
    time("2:59");
    assert(!reads.BHasClass("HasCrateReward"));
    time("3:00");
    assert(reads.BHasClass("HasCrateReward"));
    assert.equal(panel("CrateSoulValue").text, "24");
    time("20:00");
    assert.equal(panel("WaveSoulValue").text, "560");
    assert.equal(panel("CrateSoulValue").text, "58");
    const types = ["neutral_weak", "neutral_medium", "neutral_large", "neutral_vault"];
    for (const {id, counts, name, x, y, marker: override} of camps) {
        const site = panel(id);
        const visible = () => hover ? panel("CampHoverTooltip").BHasClass("HasHoveredCamp")
                                    : site.BHasClass("IsObserved");
        if (hover) site.onmouseover();
        else {
            marker.style.position = (x*100) + "% " + (y*100) + "% 0px";
            const type = override || types[counts.findLastIndex(n => n > 0)];
            for (const key of types) marker.SetHasClass(key, key === type);
            marker.SetHasClass("active", true);
        }
        for (const minute of [8, 10, 20, 30, 40, 60]) {
            time(minute + ":00");
            assert(visible(), id);
            const total = counts.reduce((sum, n, i) => sum + n *
                Math.floor(([43, 85, 189, 310][i]*(200+3*minute)+(i===3 ? 100 : 0))/200), 0);
            if (hover) {
                assert.equal(panel("CampHoverName").text, name);
                assert.equal(panel("CampHoverValue").text, total + " Souls");
            } else assert.equal(panel(id + "-label").text, String(total));
        }
        if (hover) site.onmouseout();
        else marker.SetHasClass("active", false);
        tick();
        assert(!visible());
        if (!hover) {
            marker.SetHasClass("active", true);
            tick();
            assert(visible());
        }
    }
    time("--:--");
    assert(!reads.BHasClass("HasMatchTime"));
    map.SetHasClass("gScoreboardOpen", false);
    time("20:00");
    assert(!panel("CampSoulTotals").BHasClass("HasCampSouls"));
    assert(!reads.BHasClass("HasMatchTime"));
    console.log(file, "passed 51 camps at six times, marker/hover state, readouts and clock checks");
}
check(process.argv[2], false);
check(process.argv[3], true);
