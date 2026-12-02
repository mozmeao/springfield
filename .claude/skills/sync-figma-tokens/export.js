/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

// Run with the Figma MCP `use_figma` tool on the Firefox.com Design System file. It only reads.
// Returns media/css/cms/variables/figma-tokens.json, one variable per line.
const COLLECTIONS = [
    'tokens',
    'theme-color',
    'theme-responsive',
    'theme-enterprise'
];
const variables = await figma.variables.getLocalVariablesAsync();
const byId = Object.fromEntries(
    variables.map((variable) => [variable.id, variable])
);
const isFigmaOnly = (variable) =>
    variable.name.split('/').includes('figma-only');
const round = (number, places) =>
    Math.round(number * 10 ** places) / 10 ** places;
const toColor = (color) => {
    const alpha = color.a === undefined ? 1 : round(color.a, 2);
    const channels = [color.r, color.g, color.b]
        .map((channel) => Math.round(channel * 255))
        .join(', ');
    if (alpha === 0) return 'transparent';
    return alpha === 1 ? `rgb(${channels})` : `rgba(${channels}, ${alpha})`;
};
const toValue = (raw) => {
    if (raw && raw.type === 'VARIABLE_ALIAS') {
        const target = byId[raw.id];
        return isFigmaOnly(target)
            ? toValue(Object.values(target.valuesByMode)[0])
            : '@' + target.name;
    }
    if (raw && typeof raw === 'object' && 'r' in raw) return toColor(raw);
    return typeof raw === 'number' ? round(raw, 3) : raw;
};

const collections = {};
for (const collection of await figma.variables.getLocalVariableCollectionsAsync()) {
    if (!COLLECTIONS.includes(collection.name)) continue;
    const entries = collection.variableIds
        .map((id) => byId[id])
        .filter((variable) => !isFigmaOnly(variable));
    collections[collection.name] = {
        modes: collection.modes.map((mode) => mode.name),
        variables: entries.map((variable) => [
            variable.name,
            collection.modes.map((mode) =>
                toValue(variable.valuesByMode[mode.modeId])
            )
        ])
    };
}
const shadows = [];
for (const style of await figma.getLocalEffectStylesAsync()) {
    const effects = style.effects
        .filter(
            (effect) =>
                effect.visible !== false &&
                (effect.type === 'DROP_SHADOW' ||
                    effect.type === 'INNER_SHADOW')
        )
        .map((effect) => ({
            inset: effect.type === 'INNER_SHADOW',
            x: effect.offset.x,
            y: effect.offset.y,
            blur: effect.radius,
            spread: effect.spread || 0,
            color:
                effect.boundVariables && effect.boundVariables.color
                    ? '@' + byId[effect.boundVariables.color.id].name
                    : toColor(effect.color)
        }));
    shadows.push([style.name, effects]);
}

const json = JSON.stringify;
const collectionBlocks = Object.entries(collections).map(
    ([name, collection]) => {
        const lines = collection.variables.map(
            ([path, values]) => `        ${json(path)}: ${json(values)}`
        );
        return `    ${json(name)}: {\n      "modes": ${json(collection.modes)},\n      "variables": {\n${lines.join(',\n')}\n      }\n    }`;
    }
);
const shadowLines = shadows.map(
    ([name, effects]) => `    ${json(name)}: ${json(effects)}`
);
return `{\n  "collections": {\n${collectionBlocks.join(',\n')}\n  },\n  "shadows": {\n${shadowLines.join(',\n')}\n  }\n}\n`;
