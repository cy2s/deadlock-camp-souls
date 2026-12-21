    const baseRewards = [43, 85, 189, 310];
    const rewardGrowthBasisPointsPerMinute = 150;
    const troopersPerWave = 4;
    const trooperBaseReward = 100;
    const trooperRewardPerMinute = 2;
    const crateSpawnMinute = 3;
    const crateBaseReward = 18;
    const crateRewardPerMinute = 2;

    function matchMinute() {
        let hud = map;
        while (hud && hud.id !== "Hud" && hud.paneltype !== "CitadelHud") hud = hud.GetParent();
        const bar = hud && hud.FindChildTraverse("TopBar");
        const time = bar && bar.FindChildTraverse("GameTime");
        const match = time && /^\s*(\d+):[0-5]\d\s*$/.exec(time.text);
        return match ? Number(match[1]) : null;
    }

    function campValue(counts, minute) {
        const scaleBasisPoints = 10000 + rewardGrowthBasisPointsPerMinute * minute;
        return counts.reduce((total, count, tier) => {
            const scaled = baseRewards[tier] * scaleBasisPoints / 10000;
            const reward = tier === 3 ? Math.round(scaled) : Math.floor(scaled);
            return total + count * reward;
        }, 0);
    }

    function updateReadouts(minute) {
        const readouts = map.FindChildTraverse("MapSoulReadouts");
        if (!readouts) return;
        const hasTime = minute !== null;
        const hasCrateReward = hasTime && minute >= crateSpawnMinute;
        readouts.SetHasClass("HasMatchTime", hasTime);
        readouts.SetHasClass("HasCrateReward", hasCrateReward);
        if (!hasTime) return;

        const waveLabel = readouts.FindChildTraverse("WaveSoulValue");
        const waveValue = String(troopersPerWave * (trooperBaseReward + trooperRewardPerMinute * minute));
        if (waveLabel && waveLabel.text !== waveValue) waveLabel.text = waveValue;

        if (hasCrateReward) {
            const crateLabel = readouts.FindChildTraverse("CrateSoulValue");
            const crateValue = String(crateBaseReward + crateRewardPerMinute * minute);
            if (crateLabel && crateLabel.text !== crateValue) crateLabel.text = crateValue;
        }
    }
