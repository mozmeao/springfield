/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

// Run with the Figma MCP `use_figma` tool on the Firefox.com Design System file. It only reads.
// Returns media/css/cms/variables/figma-tokens.json, one variable per line.
// Each group is one Figma collection. figma-only variables are kept so the generator can follow aliases through them.
const GROUPS = {
    tokens: 'tokens',
    themes: 'theme',
    modes: 'mode',
    breakpoints: 'theme-responsive',
    'type-scales': 'type-scale'
};
const variables = await figma.variables.getLocalVariablesAsync();
const byId = Object.fromEntries(
    variables.map((variable) => [variable.id, variable])
);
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
    if (raw && raw.type === 'VARIABLE_ALIAS') return '@' + byId[raw.id].name;
    if (raw && typeof raw === 'object' && 'r' in raw) return toColor(raw);
    return typeof raw === 'number' ? round(raw, 3) : raw;
};

const collections = await figma.variables.getLocalVariableCollectionsAsync();
const groups = Object.entries(GROUPS).map(([group, collectionName]) => {
    const collection = collections.find(
        (candidate) => candidate.name === collectionName
    );
    const entries = collection.variableIds.map((id) => {
        const valueByVariant = collection.modes.map((variant) => [
            variant.name,
            toValue(byId[id].valuesByMode[variant.modeId])
        ]);
        return [
            byId[id].name,
            group === 'tokens'
                ? valueByVariant[0][1]
                : Object.fromEntries(valueByVariant)
        ];
    });
    return [group, entries];
});
const shadows = (await figma.getLocalEffectStylesAsync()).map((style) => [
    style.name,
    style.effects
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
        }))
]);

const json = JSON.stringify;
const formatGroup = ([name, entries]) =>
    `  ${json(name)}: {\n${entries.map(([key, value]) => `    ${json(key)}: ${json(value)}`).join(',\n')}\n  }`;
const text = `{\n${[...groups, ['shadows', shadows]].map(formatGroup).join(',\n')}\n}\n`;

// Set to true to check a saved export: compare with `python .claude/skills/sync-figma-tokens/hash_export.py`.
const VERIFY = false;
if (VERIFY) {
    let hash = 0x811c9dc5;
    for (const character of text) {
        hash = Math.imul(hash ^ character.codePointAt(0), 0x01000193) >>> 0;
    }
    return { length: text.length, hash: hash.toString(16) };
}
return text;
