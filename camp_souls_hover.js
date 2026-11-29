(() => {
    "use strict";

    const camps = /* CAMP_DATA */ [];
    const baseRewards = [43, 71, 189, 310];
    const map = $.GetContextPanel();
    let layer;
    let targets = [];
    let eventTarget = null;
    let didReportHover = false;
    let didReportExit = false;

    function matchMinute() {
        let hud = map;
        while (hud && hud.id !== "Hud" && hud.paneltype !== "CitadelHud") hud = hud.GetParent();
        const bar = hud && hud.FindChildTraverse("TopBar");
        const clock = bar && bar.FindChildTraverse("GameTime");
        const match = clock && /^\s*(\d+):[0-5]\d\s*$/.exec(clock.text);
        return match ? Number(match[1]) : null;
    }

    function campValue(counts, minute) {
        const scale = 1 + 0.0108 * minute;
        return counts.reduce((total, count, tier) => {
            const reward = baseRewards[tier] * scale;
            return total + count * (tier === 3 ? Math.round(reward) : Math.floor(reward));
        }, 0);
    }

    function setText(panel, text) {
        if (panel && panel.text !== text) panel.text = text;
    }

    function refreshReadouts(minute) {
        const panel = map.FindChildTraverse("MapSoulReadouts");
        if (!panel) return;
        panel.SetHasClass("HasMatchTime", minute !== null);
        panel.SetHasClass("HasCrateReward", minute !== null && minute >= 3);
        if (minute === null) return;
        setText(panel.FindChildTraverse("WaveSoulValue"), String(400 + 8 * minute));
        if (minute >= 3) setText(panel.FindChildTraverse("CrateSoulValue"), String(18 + 2 * minute));
    }

    function bindTargets(panel) {
        eventTarget = null;
        targets = camps.map(camp => {
            const target = panel.FindChildTraverse(camp.id);
            if (!target) return null;
            const entry = {camp, target};
            if (typeof target.SetPanelEvent === "function") {
                target.SetPanelEvent("onmouseover", () => { eventTarget = entry; });
                target.SetPanelEvent("onmouseout", () => { if (eventTarget === entry) eventTarget = null; });
            }
            return entry;
        }).filter(Boolean);
    }

    function refresh() {
        if (!map.IsValid()) return;
        const panel = map.FindChildTraverse("CampSoulTotals");
        if (panel && panel !== layer) {
            layer = panel;
            bindTargets(layer);
        }
        const open = map.BHasClass("dl_midtown") && map.BHasClass("gScoreboardOpen");
        const minute = open ? matchMinute() : null;
        refreshReadouts(minute);
        if (layer) {
            const enabled = minute !== null;
            layer.SetHasClass("HasCampSouls", enabled);
            if (!enabled) eventTarget = null;
            const card = layer.FindChildTraverse("CampHoverTooltip");
            const hovered = enabled ? targets.find(e =>
                typeof e.target.BHasHoverStyle === "function" && e.target.BHasHoverStyle()
            ) || eventTarget : null;
            if (card) {
                card.SetHasClass("HasHoveredCamp", !!hovered);
                if (hovered) {
                    setText(card.FindChildTraverse("CampHoverName"), hovered.camp.name);
                    setText(card.FindChildTraverse("CampHoverValue"), campValue(hovered.camp.counts, minute) + " Souls");
                    if (!didReportHover) {
                        $.Msg("[Camp Souls] Hover displayed " + hovered.camp.id);
                        didReportHover = true;
                    }
                } else if (didReportHover && !didReportExit) {
                    $.Msg("[Camp Souls] Hover hidden");
                    didReportExit = true;
                }
            }
        }
        $.Schedule(open ? 0.05 : 0.25, refresh);
    }

    $.Schedule(0, refresh);
})();
