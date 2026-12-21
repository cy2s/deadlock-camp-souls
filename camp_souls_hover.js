(() => {
    "use strict";

    const camps = /* CAMP_DATA */ [];
    const map = $.GetContextPanel();
    let layer;
    let targets = [];
    let eventTarget = null;

    /* REWARDS */

    function setText(panel, text) {
        if (panel && panel.text !== text) panel.text = text;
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
        updateReadouts(minute);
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
                }
            }
        }
        $.Schedule(open ? 0.05 : 0.25, refresh);
    }

    $.Schedule(0, refresh);
})();
