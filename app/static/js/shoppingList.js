// ============================================
// SHOPPINGLIST.JS — Shopping List Management
// ============================================
// [volk] Adds a "Combined" view that merges the same ingredient across recipes
// (with unit conversion inside volume / weight families), per-item checkboxes,
// and export (copy, share, download .txt, print). The original per-recipe view
// is kept as "By recipe"; the chosen view is remembered. The combined view can be
// grouped by store aisle or sorted A-Z. Adding a recipe shows a toast instead of
// a blocking alert(), and recipes can be added straight from the detail page.

import * as state from './state.js';
import { formatQuantity } from './calculator.js';
import { T } from './i18n.js';

const VIEW_KEY = 'zest_shopping_view';        // 'combined' | 'recipe'
const CHECKED_KEY = 'zest_shopping_checked';  // array of combined-item keys
const GROUP_KEY = 'zest_shopping_group';      // 'aisle' | 'az'

// ---------- add / remove (upstream behaviour) ----------

export function addWtcToShoppingList(recipeId) {
    const result = state.wtcResultsCache.find(r => r.recipe.id === recipeId);
    if (!result) return;

    const portions = state.wtcPortions[recipeId] || result.recipe.servings || 4;
    const baseServ = result.recipe.servings || 4;
    const multiplier = portions / baseServ;

    const items = result.missingIngs.map(ing => ({
        name: ing.name || ing.text || '',
        quantity: ing.quantity ? ing.quantity * multiplier : null,
        unit: ing.unit || '',
    }));

    const list = [...state.shoppingList, {
        recipeName: result.recipe.title,
        recipeId: recipeId,
        servings: portions,
        items: items,
    }];
    state.setShoppingList(list);

    updateShoppingBadge();
    showShopToast(T('shop.addedToast').replace('{n}', items.length).replace('{recipe}', result.recipe.title));
}

export function addCalcToShoppingList() {
    if (!state.currentRecipeIngredients.length) return;

    const recipeName = document.getElementById('calcRecipeTitle').textContent;
    const multiplier = state.currentPortions / state.baseServings;

    const items = state.currentRecipeIngredients.map(ing => ({
        name: ing.name || ing.text || '',
        quantity: ing.quantity ? ing.quantity * multiplier : null,
        unit: ing.unit || '',
    }));

    const list = [...state.shoppingList, {
        recipeName: recipeName,
        recipeId: null,
        servings: state.currentPortions,
        items: items,
    }];
    state.setShoppingList(list);

    updateShoppingBadge();
    showShopToast(T('shop.addedToast').replace('{n}', items.length).replace('{recipe}', recipeName));
}

// From the recipe detail page. Re-adding the same recipe replaces its entry
// (new servings) instead of duplicating it.
export function addRecipeToShoppingList(recipeId, servings) {
    const r = state.currentRecipe && state.currentRecipe.id === recipeId
        ? state.currentRecipe
        : state.allRecipes.find(x => x.id === recipeId);
    if (!r || !(r.ingredients || []).length) return;
    const base = r.servings || 4;
    const portions = servings > 0 ? servings : base;
    const multiplier = portions / base;
    const items = [...r.ingredients].sort((a, b) => a.order_index - b.order_index).map(ing => ({
        name: ing.name || ing.text || '',
        quantity: ing.quantity ? ing.quantity * multiplier : null,
        unit: ing.unit || '',
    }));
    const group = { recipeName: r.title, recipeId: r.id, servings: portions, items };
    const list = [...state.shoppingList];
    const existing = list.findIndex(g => g.recipeId === r.id);
    if (existing >= 0) list[existing] = group; else list.push(group);
    state.setShoppingList(list);
    updateShoppingBadge();
    showShopToast((existing >= 0 ? T('shop.updatedToast') : T('shop.addedToast'))
        .replace('{n}', items.length).replace('{recipe}', r.title));
}

// Servings stepper next to the detail-page button.
export function stepDetailShopServings(delta) {
    const el = document.getElementById('detailShopServings');
    if (!el) return;
    const v = Math.min(100, Math.max(1, (parseInt(el.dataset.value, 10) || 1) + delta));
    el.dataset.value = v;
    el.textContent = v;
}

// Non-blocking confirmation (replaces upstream's alert()).
export function showShopToast(msg) {
    document.getElementById('shopToast')?.remove();
    const t = document.createElement('div');
    t.id = 'shopToast';
    t.className = 'fixed bottom-6 left-1/2 -translate-x-1/2 z-[80] bg-gray-900 text-white dark:bg-white dark:text-gray-900 '
        + 'pl-4 pr-2 py-2 rounded-xl shadow-lg text-sm flex items-center gap-3 transition-opacity duration-300';
    t.innerHTML = `<i class="ph-bold ph-shopping-cart text-orange-400"></i><span>${_esc(msg)}</span>
        <button class="font-bold text-orange-400 hover:text-orange-300 px-2 py-1 rounded-lg">${_esc(T('shop.viewList'))}</button>`;
    t.querySelector('button').onclick = () => { t.remove(); window.showView && window.showView('shoppingList'); };
    document.body.appendChild(t);
    setTimeout(() => { t.style.opacity = '0'; setTimeout(() => t.remove(), 300); }, 3500);
}

export function removeShoppingGroup(index) {
    const list = [...state.shoppingList];
    list.splice(index, 1);
    state.setShoppingList(list);
    updateShoppingBadge();
    renderShoppingList();
}

export function clearShoppingList() {
    if (!state.shoppingList.length) return;
    if (!confirm(T('shop.clearConfirm'))) return;
    state.setShoppingList([]);
    _saveChecked(new Set());
    updateShoppingBadge();
    renderShoppingList();
}

export function updateShoppingBadge() {
    const badge = document.getElementById('shoppingBadge');
    if (!badge) return;
    const totalItems = state.shoppingList.reduce((sum, g) => sum + g.items.length, 0);
    if (totalItems > 0) {
        badge.textContent = totalItems > 9 ? '9+' : totalItems;
        badge.classList.remove('hidden');
    } else {
        badge.classList.add('hidden');
    }
}

// ---------- merging ----------

// Units: [family, factor-to-base, display]. Volume base = tsp, weight base = g.
const UNITS = {
    tsp: ['vol', 1], tbsp: ['vol', 3], cup: ['vol', 48], 'fl oz': ['vol', 6],
    pt: ['vol', 96], qt: ['vol', 192], gal: ['vol', 768], ml: ['vol', 0.202884], l: ['vol', 202.884],
    g: ['wt', 1], kg: ['wt', 1000], oz: ['wt', 28.3495], lb: ['wt', 453.592],
};
const UNIT_ALIASES = {   // older parses / Spanish units -> canonical
    teaspoon: 'tsp', teaspoons: 'tsp', tablespoon: 'tbsp', tablespoons: 'tbsp', cups: 'cup',
    cucharadita: 'tsp', cucharada: 'tbsp', taza: 'cup', litro: 'l', onza: 'oz', libra: 'lb',
    lata: 'can', diente: 'clove', pizca: 'pinch', paquete: 'package', ramita: 'sprig',
};
const COUNT_PLURALS = {
    can: 'cans', jar: 'jars', bottle: 'bottles', package: 'packages', box: 'boxes', bag: 'bags',
    stick: 'sticks', clove: 'cloves', sprig: 'sprigs', stalk: 'stalks', bunch: 'bunches',
    head: 'heads', slice: 'slices', pinch: 'pinches', dash: 'dashes', handful: 'handfuls', rack: 'racks',
};
// Words that don't change what you buy.
const DESCRIPTORS = new Set([
    'large', 'medium', 'small', 'medium-sized', 'big', 'fresh', 'freshly', 'organic', 'whole',
    'chopped', 'diced', 'minced', 'sliced', 'finely', 'coarsely', 'roughly', 'thinly',
    'no-salt-added', 'low-sodium', 'reduced-sodium', 'extra-virgin', 'packed', 'good', 'quality',
    'ripe', 'raw', 'peeled', 'trimmed', 'drained', 'rinsed', 'grated', 'shredded', 'squeezed',
]);

function _canonUnit(u) {
    if (!u) return '';
    const k = String(u).trim().toLowerCase().replace(/\.$/, '');
    return UNIT_ALIASES[k] || k;
}

function _singular(w) {
    if (w.length <= 3 || w.endsWith('ss')) return w;
    if (w.endsWith('ies')) return w.slice(0, -3) + 'y';
    if (/(oes|ches|shes|xes|ses)$/.test(w)) return w.slice(0, -2);
    if (w.endsWith('s')) return w.slice(0, -1);
    return w;
}

// Normalised key used to match the same ingredient across recipes.
export function ingredientKey(name) {
    let s = String(name || '').toLowerCase()
        .replace(/\([^)]*\)/g, ' ')
        .replace(/\s+-\s+.*$/, '')
        .replace(/,.*$/, '')
        .replace(/\b(low|reduced)\s+sodium\b/g, '$1-sodium')
        .replace(/\bextra\s+virgin\b/g, 'extra-virgin')
        .replace(/[^a-z0-9ñáéíóúü\s-]/g, ' ');
    const words = s.split(/\s+/).filter(w => w && !DESCRIPTORS.has(w));
    if (!words.length) return String(name || '').toLowerCase().trim();
    words[words.length - 1] = _singular(words[words.length - 1]);
    return words.join(' ');
}

function _displayName(name) {
    return String(name || '').replace(/\([^)]*\)/g, '').replace(/\s+-\s+.*$/, '').replace(/,.*$/, '')
        .replace(/\s+/g, ' ').trim() || name;
}

// Best unit for a total in a family, given the units it came from.
function _presentAmount(family, base, srcUnits) {
    const units = [...srcUnits];
    if (units.length === 1) {
        const u = units[0];
        return { qty: base / UNITS[u][1], unit: u };
    }
    if (family === 'vol') {
        const metric = units.every(u => u === 'ml' || u === 'l');
        if (metric) return base >= 202.884 ? { qty: base / 202.884, unit: 'l' } : { qty: base / 0.202884, unit: 'ml' };
        if (base >= 12) return _niceCups(base);
        if (base >= 3) return { qty: base / 3, unit: 'tbsp' };
        return { qty: base, unit: 'tsp' };
    }
    const metric = units.every(u => u === 'g' || u === 'kg');
    if (metric) return base >= 1000 ? { qty: base / 1000, unit: 'kg' } : { qty: base, unit: 'g' };
    return base >= 453.592 ? { qty: base / 453.592, unit: 'lb' } : { qty: base / 28.3495, unit: 'oz' };
}

// Cups that don't land on a kitchen fraction become "<cups> + <n> tbsp".
const NICE = [0, 1 / 4, 1 / 3, 1 / 2, 2 / 3, 3 / 4];
function _niceCups(baseTsp) {
    const cups = baseTsp / 48;
    const whole = Math.floor(cups), frac = cups - whole;
    if (NICE.some(f => Math.abs(frac - f) < 0.012) || Math.abs(frac - 1) < 0.012) return { qty: cups, unit: 'cup' };
    // Pick the fraction whose leftover is closest to whole tablespoons (ties: fewer tbsp).
    let best = null;
    for (const f of NICE.filter(f => f <= frac)) {
        const tbsp = Math.round((frac - f) * 16), err = Math.abs((frac - f) * 16 - tbsp);
        if (!best || err < best.err - 1e-9 || (Math.abs(err - best.err) < 1e-9 && tbsp < best.tbsp)) best = { f, tbsp, err };
    }
    if (best.tbsp === 0) return { qty: whole + best.f, unit: 'cup' };
    return { qty: whole + best.f, unit: 'cup', extra: `${best.tbsp} tbsp` };
}

function _fmtAmount(qty, unit, extra) {
    if (extra && !(qty > 0)) return extra;
    const q = qty != null ? formatQuantity(qty) : '';
    if (!unit) return q;
    const plurals = { ...COUNT_PLURALS, cup: 'cups' };
    const plural = qty != null && qty > 1 && plurals[unit] ? plurals[unit] : unit;
    return `${q} ${plural}`.trim() + (extra ? ` + ${extra}` : '');
}

// ---------- store aisles ----------
// Order = the order aisles are shown (a typical walk through a US grocery store).
export const AISLES = ['produce', 'bakery', 'meat', 'dairy', 'frozen', 'pantry', 'baking', 'spices', 'drinks', 'other'];
const HERBS = 'basil|parsley|cilantro|dill|mint|thyme|rosemary|sage|chives|tarragon|oregano|bay lea(?:f|ves)';
// First match wins, so specific rules come before broad ones.
const AISLE_RULES = [
    ['frozen',  /\bfrozen\b|ice cream/],
    ['pantry',  /vinegar|\b(broth|stock|bouillon|consomm)|better than bouillon/],
    ['drinks',  /\b(wine|rum|vodka|whiske?y|bourbon|cognac|brandy|vermouth|beer|sherry|tequila|liqueur|sake|coffee|espresso|tea)\b/],
    ['pantry',  /coconut (milk|cream)|tomato (paste|sauce|puree)|(crushed|canned|diced|whole peeled|san marzano) tomato|sun-dried tomato/],
    ['pantry',  /\b(chickpeas?|garbanzo|lentils?|(black|kidney|pinto|cannellini|white|navy|refried) beans?)\b/],
    ['pantry',  /\b(tahini|peanut butter|almond butter|jam|jelly|honey|maple syrup|molasses|mayonnaise|mayo|miracle whip|mustard|ketchup|relish|hot sauce|tabasco|soy sauce|tamari|fish sauce|worcestershire|salsa|dressing|bbq sauce|barbecue sauce|adobo|sriracha|pesto|marinara|capers|olives|pickles?|pomegranate molasses|marmite|vegemite|applesauce|nutella)\b/],
    ['pantry',  /\boils?\b|cooking spray/],
    ['pantry',  /\b(rice|pasta|spaghetti|penne|pappardelle|linguine|fettuccine|macaroni|noodles|quinoa|oats|couscous|bulgur|farro|barley|breadcrumbs|bread crumbs|panko|tortilla chips|crackers|cereal)\b/],
    ['meat',    /\b(chicken|beef|pork|turkey|sausages?|bacon|ham|lamb|veal|chuck|brisket|short ribs|ribs|steaks?|meatballs?|prosciutto|pancetta|chorizo|hamburger|patties|salami|pepperoni|duck)\b/],
    ['meat',    /\b(shrimp|prawns?|salmon|tuna|cod|halibut|tilapia|fish|sardines?|anchov\w*|scallops?|crab|lobster|clams?|mussels|oysters?)\b/],
    ['dairy',   /\b(milk|buttermilk|half-and-half|cream|butter|ghee|cheese|cheddar|mozzarella|parmesan|parmigiano|pecorino|romano|locatelli|feta|ricotta|mascarpone|swiss|gruyere|provolone|yogh?urt|eggs?|egg (yolks?|whites?))\b/],
    ['spices',  /\bseasoning\b|\b(aleppo|mexican oregano|bay lea(f|ves)|maldon)\b/],
    ['baking',  /\bflour\b/],
    ['bakery',  /\b(bread|buns?|rolls?|tortillas?|pita|naan|bagels?|baguette|croissants?|english muffins?)\b/],
    ['spices',  /\b(salt|peppercorns?|(black|white|ground|cracked|cayenne) pepper|red pepper flakes|crushed red pepper|chili flakes)\b|^pepper$|salt and pepper/],
    ['baking',  /\b(flour|sugar|baking (soda|powder)|yeast|vanilla|extract|cocoa|chocolate|chips|cornstarch|corn starch|gelatin|sweetener|swerve|allulose|erythritol|marshmallows?|sprinkles|confectioners|protein powder|walnuts|pecans|almonds|pistachios|hazelnuts|cashews|peanuts|pine nuts|coconut|raisins|dates|nuts?|sesame seeds|chia|flax|pepitas|pumpkin seeds|sunflower seeds)\b/],
    ['spices',  new RegExp(`\\b(dried|ground|powder(ed)?|flakes|seasoning|rub)\\b.*|\\b(${HERBS})\\b.*\\b(dried|ground)\\b`)],
    ['produce', new RegExp(`\\b(onions?|garlic|shallots?|scallions?|green onions?|leeks?|carrots?|celery|potato(es)?|yams?|squash|zucchini|pumpkin|tomato(es)?|lettuce|romaine|greens|spinach|kale|arugula|escarole|chicory|watercress|cabbage|broccoli|cauliflower|brussels|bell peppers?|peppers?|jalape[nñ]os?|chil(e|i)s?|chilies|poblanos?|avocados?|lemons?|limes?|oranges?|apples?|bananas?|pears?|peaches?|berries|blueberries|strawberries|raspberries|cherries|grapes|pineapple|mango(es)?|mushrooms?|cucumbers?|ginger|herbs?|${HERBS}|corn|peas|green beans|eggplants?|beets?|radish(es)?|fennel|pomegranate|lemon juice|lime juice|zest|sprouts?|asparagus|okra|turnips?|parsnips?|bok choy)\\b`)],
    ['spices',  /\b(paprika|cumin|cinnamon|nutmeg|cloves|allspice|cardamom|turmeric|garam masala|curry|cayenne|fenugreek|saffron|msg|accent|za'?atar|sumac|aleppo|star anise|coriander|fennel seeds?|mustard seeds?)\b/],
];
const UNIT_AISLE = { can: 'pantry', jar: 'pantry', bottle: 'pantry' };

export function aisleFor(name, unit) {
    const n = String(name || '').toLowerCase();
    // Proteins and dairy stay put even in cans/jars (e.g. tinned sardines); other canned goods are pantry.
    for (const [aisle, re] of AISLE_RULES) {
        if (re.test(n)) {
            if (UNIT_AISLE[unit] && aisle === 'produce') return UNIT_AISLE[unit];
            return aisle;
        }
    }
    return UNIT_AISLE[unit] || 'other';
}

// "4 garlic cloves" / "1 head broccoli"-style names carry the unit inside the name.
function _unitFromName(item) {
    if (item.unit) return item;
    const m = String(item.name || '').match(/^(.*?\S)\s+(cloves?|sprigs?|stalks?|heads?)$/i)
        || String(item.name || '').match(/^(?:(?:large|medium|small)\s+)?(heads?|bunch(?:es)?)\s+(?:of\s+)?(.+)$/i);
    if (!m) return item;
    const [unitWord, name] = /^(heads?|bunch(?:es)?)$/i.test(m[1]) ? [m[1], m[2]] : [m[2], m[1]];
    const w = unitWord.toLowerCase();
    const unit = w.startsWith('bunch') ? 'bunch' : w.replace(/s$/, '');
    return { ...item, name, unit };
}

// Combine every item of every recipe group into one list.
export function combineShoppingList(groups) {
    const byKey = new Map();
    groups.forEach(group => {
        (group.items || []).forEach(item => {
            item = _unitFromName(item);
            const key = ingredientKey(item.name);
            if (!key) return;
            let row = byKey.get(key);
            if (!row) {
                row = { key, name: _displayName(item.name), recipes: new Set(), parts: new Map(),
                        aisle: aisleFor(item.name, _canonUnit(item.unit)) };
                byKey.set(key, row);
            }
            row.recipes.add(group.recipeName);
            const unit = _canonUnit(item.unit);
            const qty = typeof item.quantity === 'number' && item.quantity > 0 ? item.quantity : null;
            const fam = UNITS[unit] ? UNITS[unit][0] : null;
            const partKey = fam || (unit ? `u:${unit}` : (qty != null ? 'count' : 'none'));
            let part = row.parts.get(partKey);
            if (!part) { part = { family: fam, unit, base: 0, units: new Set(), any: false }; row.parts.set(partKey, part); }
            if (qty != null) {
                part.base += fam ? qty * UNITS[unit][1] : qty;
                part.any = true;
                if (fam) part.units.add(unit);
            }
        });
    });

    return [...byKey.values()].map(row => {
        const amounts = [], exact = [];
        for (const part of row.parts.values()) {
            if (!part.any) continue;
            if (part.family) {
                const { qty, unit, extra } = _presentAmount(part.family, part.base, part.units);
                amounts.push(_fmtAmount(qty, unit, extra));
            } else {
                // Whole-unit items (cans, cloves, lemons...) round up to what you can buy.
                const buy = Math.ceil(part.base - 1e-6);
                amounts.push(_fmtAmount(buy, part.unit));
                if (Math.abs(buy - part.base) > 1e-6) exact.push(formatQuantity(part.base));
            }
        }
        return { key: row.key, name: row.name, amount: amounts.join(' + '), recipes: [...row.recipes], aisle: row.aisle,
                 needed: exact.length ? exact.join(' + ') : '' };
    }).sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base' }));
}

// ---------- checked state ----------

function _loadChecked() {
    try { return new Set(JSON.parse(localStorage.getItem(CHECKED_KEY) || '[]')); } catch { return new Set(); }
}
function _saveChecked(set) {
    try { localStorage.setItem(CHECKED_KEY, JSON.stringify([...set])); } catch { /* ignore */ }
}
export function toggleShopItem(key) {
    const set = _loadChecked();
    set.has(key) ? set.delete(key) : set.add(key);
    _saveChecked(set);
    renderShoppingList();
}
export function clearCheckedShopItems() {
    _saveChecked(new Set());
    renderShoppingList();
}

// ---------- view switching ----------

function _view() {
    return localStorage.getItem(VIEW_KEY) === 'recipe' ? 'recipe' : 'combined';
}
export function setShoppingView(view) {
    try { localStorage.setItem(VIEW_KEY, view === 'recipe' ? 'recipe' : 'combined'); } catch { /* ignore */ }
    renderShoppingList();
}

function _grouping() {
    return localStorage.getItem(GROUP_KEY) === 'az' ? 'az' : 'aisle';
}
export function setShoppingGrouping(g) {
    try { localStorage.setItem(GROUP_KEY, g === 'az' ? 'az' : 'aisle'); } catch { /* ignore */ }
    renderShoppingList();
}
// [[aisleId|null, rows]] in display order.
function _sections(rows) {
    if (_grouping() === 'az') return [[null, rows]];
    return AISLES.map(a => [a, rows.filter(r => r.aisle === a)]).filter(([, rs]) => rs.length);
}

// ---------- export ----------

function _exportText() {
    const checked = _loadChecked();
    const rows = combineShoppingList(state.shoppingList);
    const todo = rows.filter(r => !checked.has(r.key));
    const date = new Date().toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
    const recipes = state.shoppingList.map(g => `${g.recipeName} (${g.servings} ${T('shop.servings')})`).join(', ');
    const lines = [`${T('shop.title')} — ${date}`, `${T('shop.forRecipes')}: ${recipes}`, ''];
    _sections(todo).forEach(([aisle, rs], i) => {
        if (aisle) { if (i) lines.push(''); lines.push(T('shop.aisle.' + aisle).toUpperCase()); }
        rs.forEach(r => lines.push(`[ ] ${r.amount ? r.amount + ' ' : ''}${r.name}`));
    });
    if (todo.length < rows.length) lines.push('', `(${rows.length - todo.length} ${T('shop.alreadyChecked')})`);
    return lines.join('\n');
}

export async function copyShoppingList() {
    const text = _exportText();
    try {
        await navigator.clipboard.writeText(text);
    } catch {
        // Clipboard API needs a secure context; fall back to a hidden textarea.
        const ta = document.createElement('textarea');
        ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
        document.body.appendChild(ta); ta.select();
        try { document.execCommand('copy'); } finally { ta.remove(); }
    }
    _flash(T('shop.copied'));
}

export async function shareShoppingList() {
    const text = _exportText();
    if (navigator.share) {
        try { await navigator.share({ title: T('shop.title'), text }); } catch { /* cancelled */ }
    } else {
        copyShoppingList();
    }
}

export function downloadShoppingList() {
    const blob = new Blob([_exportText() + '\n'], { type: 'text/plain;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `shopping-list-${new Date().toISOString().slice(0, 10)}.txt`;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

export function printShoppingList() {
    const checked = _loadChecked();
    const rows = combineShoppingList(state.shoppingList).filter(r => !checked.has(r.key));
    const w = window.open('', '_blank');
    if (!w) { downloadShoppingList(); return; }
    const recipes = state.shoppingList.map(g => _esc(g.recipeName)).join(' · ');
    w.document.write(`<!DOCTYPE html><html><head><meta charset="utf-8"><title>${_esc(T('shop.title'))}</title>
        <style>body{font:14px/1.5 system-ui,sans-serif;margin:2rem;color:#111}h1{font-size:20px;margin:0 0 .25rem}
        p{color:#666;margin:0 0 1rem}.cols{columns:2;column-gap:2rem}section{break-inside:avoid;margin-bottom:.75rem}
        h2{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:#c2410c;margin:0 0 .2rem}
        ul{list-style:none;padding:0;margin:0}li{padding:.15rem 0}li:before{content:"☐ ";}b{font-weight:600}
        </style></head><body>
        <h1>${_esc(T('shop.title'))}</h1><p>${recipes}</p><div class="cols">
        ${_sections(rows).map(([aisle, rs]) => `<section>${aisle ? `<h2>${_esc(T('shop.aisle.' + aisle))}</h2>` : ''}<ul>
            ${rs.map(r => `<li>${r.amount ? `<b>${_esc(r.amount)}</b> ` : ''}${_esc(r.name)}</li>`).join('')}</ul></section>`).join('')}
        </div><script>window.onload=()=>{window.print();}<\/script></body></html>`);
    w.document.close();
}

// ---------- rendering ----------

function _esc(s) {
    return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function _flash(msg) {
    const el = document.getElementById('shopListFlash');
    if (!el) return;
    el.textContent = msg;
    el.classList.remove('opacity-0');
    clearTimeout(_flash._t);
    _flash._t = setTimeout(() => el.classList.add('opacity-0'), 1800);
}

function _toolbar(view, checkedCount) {
    const tab = (id, icon, label) => `
        <button onclick="setShoppingView('${id}')"
            class="px-3 py-1.5 rounded-lg text-sm font-medium flex items-center gap-1.5 transition-colors ${view === id
                ? 'bg-white dark:bg-gray-700 text-orange-600 shadow-sm'
                : 'text-gray-500 hover:text-gray-800 dark:hover:text-white'}">
            <i class="ph-bold ${icon}"></i> ${label}
        </button>`;
    const btn = (fn, icon, label) => `
        <button onclick="${fn}()" title="${_esc(label)}"
            class="p-2 rounded-lg text-gray-500 hover:text-orange-600 hover:bg-orange-50 dark:hover:bg-gray-700 transition-colors flex items-center gap-1.5 text-sm">
            <i class="ph-bold ${icon} text-lg"></i><span class="hidden sm:inline">${label}</span>
        </button>`;
    return `
        <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="inline-flex bg-gray-100 dark:bg-gray-900/60 rounded-xl p-1">
                ${tab('combined', 'ph-list-checks', T('shop.viewCombined'))}
                ${tab('recipe', 'ph-cooking-pot', T('shop.viewByRecipe'))}
            </div>
            <div class="flex items-center gap-1">
                <span id="shopListFlash" class="text-xs text-green-600 transition-opacity opacity-0 mr-1"></span>
                ${btn('copyShoppingList', 'ph-copy', T('shop.copy'))}
                ${navigator.share ? btn('shareShoppingList', 'ph-share-network', T('shop.share')) : ''}
                ${btn('downloadShoppingList', 'ph-download-simple', T('shop.download'))}
                ${btn('printShoppingList', 'ph-printer', T('shop.print'))}
            </div>
        </div>
        ${view === 'combined' && checkedCount ? `
            <div class="flex justify-end -mt-2">
                <button onclick="clearCheckedShopItems()" class="text-xs text-gray-400 hover:text-orange-600">${T('shop.uncheckAll')} (${checkedCount})</button>
            </div>` : ''}`;
}

function _renderByRecipe() {
    return state.shoppingList.map((group, gi) => `
        <div class="bg-white dark:bg-gray-800 rounded-2xl border border-gray-200 dark:border-gray-700 overflow-hidden">
            <div class="flex items-center justify-between px-5 py-3 bg-gray-50 dark:bg-gray-900/50 border-b border-gray-200 dark:border-gray-700">
                <div>
                    <h4 class="font-bold text-gray-800 dark:text-white text-sm">${_esc(group.recipeName)}</h4>
                    <p class="text-xs text-gray-400">${group.servings} ${T('shop.servings')} · ${group.items.length} ${T('shop.ingredients')}</p>
                </div>
                <button onclick="removeShoppingGroup(${gi})" class="text-gray-400 hover:text-red-500 transition-colors p-1">
                    <i class="ph-bold ph-x text-sm"></i>
                </button>
            </div>
            <div class="divide-y divide-gray-100 dark:divide-gray-700">
                ${group.items.map(item => {
                    const qty = item.quantity ? formatQuantity(item.quantity) : '';
                    return `
                        <div class="flex items-center px-5 py-2.5 text-sm">
                            <div class="w-14 text-right font-bold text-orange-500 shrink-0">${qty}</div>
                            <div class="w-20 text-center text-gray-400 text-xs shrink-0 px-2">${_esc(item.unit)}</div>
                            <div class="flex-1 text-gray-700 dark:text-gray-300">${_esc(item.name)}</div>
                        </div>
                    `;
                }).join('')}
            </div>
        </div>
    `).join('');
}

function _renderCombined(rows, checked) {
    const todo = rows.filter(r => !checked.has(r.key));
    const done = rows.filter(r => checked.has(r.key));
    const multi = state.shoppingList.length > 1;
    const row = (r, isDone) => `
        <label class="flex items-start gap-3 px-5 py-2.5 text-sm cursor-pointer hover:bg-orange-50/50 dark:hover:bg-gray-700/40">
            <input type="checkbox" ${isDone ? 'checked' : ''} onchange="toggleShopItem(${_esc(JSON.stringify(r.key))})"
                class="mt-0.5 w-4 h-4 accent-orange-500 shrink-0">
            <div class="flex-1 min-w-0 ${isDone ? 'line-through text-gray-400' : ''}">
                <div>
                    ${r.amount ? `<span class="font-bold ${isDone ? '' : 'text-orange-500'}">${_esc(r.amount)}</span> ` : ''}
                    <span class="${isDone ? '' : 'text-gray-800 dark:text-gray-200'}">${_esc(r.name)}</span>
                </div>
                ${multi || r.needed ? `<div class="text-xs text-gray-400 truncate">${[
                    r.needed ? _esc(T('shop.needed').replace('{n}', r.needed)) : '',
                    multi ? r.recipes.map(_esc).join(' · ') : ''].filter(Boolean).join(' · ')}</div>` : ''}
            </div>
        </label>`;
    const recipes = state.shoppingList.map((g, gi) => `
        <span class="inline-flex items-center gap-1 bg-gray-100 dark:bg-gray-700 rounded-full pl-3 pr-1 py-0.5 text-xs text-gray-600 dark:text-gray-300">
            ${_esc(g.recipeName)} <span class="text-gray-400">· ${g.servings}</span>
            <button onclick="removeShoppingGroup(${gi})" class="p-0.5 hover:text-red-500" title="${_esc(T('shop.removeRecipe'))}"><i class="ph-bold ph-x text-[10px]"></i></button>
        </span>`).join('');
    const grouping = _grouping();
    const gbtn = (id, label) => `<button onclick="setShoppingGrouping('${id}')" class="px-2 py-0.5 rounded-md ${grouping === id
        ? 'bg-white dark:bg-gray-700 text-orange-600 shadow-sm' : 'hover:text-gray-800 dark:hover:text-white'}">${label}</button>`;
    const heading = text => `<div class="px-5 pt-3 pb-1 text-[11px] font-bold uppercase tracking-wider text-orange-600/80 bg-gray-50/60 dark:bg-gray-900/30">${text}</div>`;
    const body = _sections(todo).map(([aisle, rs]) =>
        (aisle ? heading(_esc(T('shop.aisle.' + aisle))) : '') + rs.map(r => row(r, false)).join('')).join('')
        + (done.length ? heading(_esc(T('shop.checkedSection'))) + done.map(r => row(r, true)).join('') : '');
    return `
        <div class="flex flex-wrap gap-1.5">${recipes}</div>
        <div class="bg-white dark:bg-gray-800 rounded-2xl border border-gray-200 dark:border-gray-700 overflow-hidden">
            <div class="px-5 py-2 bg-gray-50 dark:bg-gray-900/50 border-b border-gray-200 dark:border-gray-700 text-xs text-gray-500 flex items-center justify-between gap-2">
                <span>${todo.length} ${T('shop.itemsToBuy')}${done.length ? ` · ${done.length} ${T('shop.inCart')}` : ''}</span>
                <span class="inline-flex bg-gray-100 dark:bg-gray-900/60 rounded-lg p-0.5 gap-0.5">${gbtn('aisle', T('shop.groupAisle'))}${gbtn('az', T('shop.groupAZ'))}</span>
            </div>
            <div class="divide-y divide-gray-100 dark:divide-gray-700">${body}</div>
        </div>`;
}

export function renderShoppingList() {
    const empty = document.getElementById('shopListEmpty');
    const content = document.getElementById('shopListContent');
    const clearBtn = document.getElementById('btnClearShopList');

    if (!state.shoppingList.length) {
        empty.classList.remove('hidden');
        content.classList.add('hidden');
        clearBtn.classList.add('hidden');
        return;
    }

    empty.classList.add('hidden');
    content.classList.remove('hidden');
    clearBtn.classList.remove('hidden');

    const view = _view();
    const rows = combineShoppingList(state.shoppingList);
    // Forget checks for items no longer on the list.
    const live = new Set(rows.map(r => r.key));
    const checked = new Set([..._loadChecked()].filter(k => live.has(k)));
    _saveChecked(checked);

    content.innerHTML = _toolbar(view, checked.size)
        + (view === 'combined' ? _renderCombined(rows, checked) : _renderByRecipe());
}

// Show the badge for a list restored from localStorage.
if (document.readyState === 'loading') window.addEventListener('DOMContentLoaded', updateShoppingBadge, { once: true });
else updateShoppingBadge();

// --- Window Exposure ---
window.addWtcToShoppingList = addWtcToShoppingList;
window.addCalcToShoppingList = addCalcToShoppingList;
window.removeShoppingGroup = removeShoppingGroup;
window.clearShoppingList = clearShoppingList;
window.setShoppingView = setShoppingView;
window.toggleShopItem = toggleShopItem;
window.clearCheckedShopItems = clearCheckedShopItems;
window.copyShoppingList = copyShoppingList;
window.shareShoppingList = shareShoppingList;
window.downloadShoppingList = downloadShoppingList;
window.printShoppingList = printShoppingList;
window.setShoppingGrouping = setShoppingGrouping;
window.addRecipeToShoppingList = addRecipeToShoppingList;
window.stepDetailShopServings = stepDetailShopServings;
