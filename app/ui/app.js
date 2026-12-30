import { escapeText, estimate, icon, quantity, recipeArt, routeResult } from "./view.js";
import { offerExport } from "./addon.js";

const $ = id => document.getElementById(id);
const base = "/api/professions/alchemy/midnight";
const recipes = new Map();
const basket = new Map();
const favourites = new Set();
let selected, page, tier, timer, noticeTimer, pending;
const craftCount = () => $("selection").querySelector("input");
const currentPanel = () => ({recipes: $("quote"), shopping: $("basket-quote"), levelling: $("route")})[page];

for (const el of document.querySelectorAll("[data-icon]")) el.innerHTML = icon(el.dataset.icon);
$("help").onclick = () => $("guide").showModal();
$("close").onclick = () => $("guide").close();

async function request(path, signal, payload) {
  const options = payload ? {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)
  } : {};
  const response = await fetch(base + path, {...options, signal, cache: "no-store"});
  if (!response.ok) {
    if (response.status === 422) {
      const {detail} = await response.json();
      throw new Error(typeof detail === "string" ? detail : "Check the values and try again.");
    }
    if (response.status === 404) throw new Error("Recipe unavailable. Reload to update the catalogue.");
    throw new Error("Blizzard data unavailable. Please try again.");
  }
  // Never display a rounded JSON integer as an exact purchase price.
  return JSON.parse(await response.text(), (key, value, context) => {
    if (typeof value !== "number" || Number.isSafeInteger(value)) return value;
    if (context?.source && /^\d+$/.test(context.source)) return BigInt(context.source);
    throw new Error("This value is too large for this browser. Try fewer crafts.");
  });
}

function failure(container, error, retry) {
  container.innerHTML = `<div class="empty" role="alert"><p>${escapeText(error.message)}</p>
    <button type="button" class="secondary">Try again</button></div>`;
  container.querySelector("button").onclick = retry;
}

function market(time) {
  $("market").classList.toggle("ready", Boolean(time));
  const stamp = time ? new Date(time) : null;
  $("market").textContent = stamp
    ? `Auction House · ${stamp.toISOString().slice(11, 16)} UTC`
    : "Regional Auction House";
  $("market").title = stamp ? `Snapshot fetched ${stamp.toUTCString()}` : "";
}

function cancel() {
  clearTimeout(timer);
  pending?.abort();
  market(null);
  $("refresh").disabled = false;
}

// A single visible workspace owns requests. An edit invalidates the previous
// estimate immediately, including responses still parsing after an abort.
async function load(path, payload, render) {
  cancel();
  pending = new AbortController();
  const {signal} = pending;
  const target = currentPanel();
  $("refresh").disabled = true;
  target.innerHTML = '<div class="empty loading">Checking Auction House prices…</div>';
  try {
    const data = await request(path, signal, payload);
    if (signal.aborted) return;
    target.innerHTML = render(data);
    offerExport(target, data);
    market(data.auction_snapshot_fetched_at);
  } catch (error) {
    if (!signal.aborted) failure(target, error, refresh);
  } finally {
    if (!signal.aborted) $("refresh").disabled = false;
  }
}

function renderBook() {
  const term = $("search").value.trim().toLowerCase();
  const category = $("category").value;
  const starred = $("stars").ariaPressed === "true";
  const rows = [...recipes.values()].filter(recipe =>
    recipe.recipe_name.toLowerCase().includes(term)
    && (!category || recipe.categories.includes(category))
    && (!starred || favourites.has(recipe.recipe_id)));
  $("matches").textContent = rows.length;
  $("results").innerHTML = rows.map(r => `
    <button class="recipe" data-id="${r.recipe_id}" aria-current="${selected === r.recipe_id}">
      ${recipeArt(r)}
      <span>${escapeText(r.recipe_name)}<small>${escapeText(r.category)}</small></span>
      ${favourites.has(r.recipe_id) ? icon("star") : selected === r.recipe_id ? icon("right") : ""}
    </button>`).join("") || `<div class="empty">${starred ? "No matching favourites. Star a recipe to save it here." : "No matching recipes."}</div>`;
}

function selectRecipe(id) {
  selected = id;
  const recipe = recipes.get(id);
  renderBook();
  $("selection").innerHTML = `
    <div class="identity">
      ${recipeArt(recipe)}
      <div><div class="eyebrow">${escapeText(recipe.category)}</div><h2>${escapeText(recipe.recipe_name)}</h2></div>
      <button aria-label="Favourite recipe" title="Favourite recipe" aria-pressed="${favourites.has(id)}" id="favourite">${icon("star")}</button>
    </div>
    <div class="row order">
      <div>Crafts ${quantity(id, 1, "Crafts")}</div>
      <button class="primary" id="add">${icon("basket")} Add to shopping list</button>
    </div>`;
  $("favourite").onclick = () => {
    if (favourites.has(id)) favourites.delete(id);
    else favourites.add(id);
    $("favourite").ariaPressed = String(favourites.has(id));
    renderBook();
  };
  $("add").onclick = addToBasket;
  quote();
}

$("results").onclick = event => {
  const row = event.target.closest(".recipe");
  if (!row) return;
  selectRecipe(Number(row.dataset.id));
  if (matchMedia("(max-width: 800px)").matches) {
    $("detail").focus({preventScroll: true});
    $("detail").scrollIntoView({block:"start"});
  } else $("results").querySelector('[aria-current="true"]').focus({preventScroll:true});
};
$("search").oninput = $("category").onchange = () => {
  renderBook();
  $("results").scrollTop = 0;
};
$("stars").onclick = () => {
  $("stars").ariaPressed = String($("stars").ariaPressed !== "true");
  $("stars").title = $("stars").ariaPressed === "true" ? "Show all recipes" : "Show favourites only";
  renderBook();
};

function quote() {
  if (craftCount().reportValidity()) {
    load(`/recipes/${selected}/cost?crafts=${craftCount().valueAsNumber}`, null, estimate);
  } else {
    $("quote").innerHTML = '<p class="empty">Enter a positive whole number of crafts.</p>';
  }
}

function updateCount() {
  $("count").textContent = basket.size;
  $("clear").hidden = !basket.size;
}

function addToBasket() {
  if (!craftCount().reportValidity()) return;
  const amount = craftCount().valueAsNumber;
  const total = (basket.get(selected) || 0) + amount;
  clearTimeout(noticeTimer);
  if (Number.isSafeInteger(total)) {
    basket.set(selected, total);
    updateCount();
    $("notice").innerHTML = `${icon("check")} Added ${amount} × ${escapeText(recipes.get(selected).recipe_name)} <a href="#shopping">View list</a>`;
  } else $("notice").textContent = "Too many crafts. Reduce the quantity.";
  noticeTimer = setTimeout(() => $("notice").replaceChildren(), 4000);
}

function renderCart() {
  updateCount();
  $("cart").innerHTML = [...basket].map(([id, n]) => {
    const r = recipes.get(id);
    return `<div class="cart-line">
      <div class="item">${recipeArt(r)}${escapeText(r.recipe_name)}</div>
      ${quantity(id, n, "Crafts for " + r.recipe_name)}
      <button data-remove="${id}" aria-label="Remove ${escapeText(r.recipe_name)}">${icon("close")}</button>
    </div>`;
  }).join("") || "<p>Add recipes to calculate a combined estimate.</p>";
  priceCart();
}

function priceCart() {
  cancel();
  if (!basket.size) {
    $("basket-quote").innerHTML = '<div class="empty"><h2>Your list is empty</h2><p>Shared reagents will be priced together here.</p></div>';
    return;
  }
  const invalid = $("cart").querySelector(":invalid");
  if (invalid) {
    $("basket-quote").innerHTML = '<p class="empty">Enter a positive whole number for each recipe.</p>';
    return;
  }
  const rows = [...basket].map(([recipe_id, crafts]) => ({recipe_id, crafts}));
  load("/shopping-list", {recipes: rows}, data => estimate(data, "Combined reagents"));
}

$("clear").onclick = () => {
  if (confirm("Remove all recipes from your shopping list?")) {
    basket.clear();
    renderCart();
  }
};
$("cart").onclick = event => {
  const button = event.target.closest("[data-remove]");
  if (button) {
    basket.delete(Number(button.dataset.remove));
    renderCart();
  }
};

for (const area of [$("cart"), $("selection")]) {
  area.addEventListener("click", event => {
    const button = event.target.closest("[data-step]");
    if (!button) return;
    const input = button.parentElement.querySelector("input");
    input.stepUp(Number(button.dataset.step));
    input.dispatchEvent(new Event("input", {bubbles:true}));
  });
  area.oninput = event => {
    const input = event.target;
    const stepper = input.closest(".stepper");
    stepper.firstElementChild.disabled = input.valueAsNumber <= 1;
    stepper.lastElementChild.disabled = input.valueAsNumber >= Number.MAX_SAFE_INTEGER;
    cancel();
    if (!input.validity.valid) {
      currentPanel().innerHTML = '<p class="empty">Enter a positive whole number of crafts.</p>';
      return;
    }
    if (area === $("cart")) basket.set(Number(stepper.dataset.id), input.valueAsNumber);
    currentPanel().innerHTML = '<div class="empty loading">Updating estimate…</div>';
    timer = setTimeout(area === $("cart") ? priceCart : quote, 240);
  };
}

const scenario = $("scenario");
function resetRoute() {
  cancel();
  $("route").innerHTML = '<div class="empty"><h2>Conditional route</h2><p>Set a goal and add skill rules to compare the cost of eligible recipes.</p></div>';
}

function addRule() {
  resetRoute();
  const options = [...recipes.values()].map(r =>
    `<option value="${r.recipe_id}">${escapeText(r.recipe_name)}</option>`).join("");
  const row = document.createElement("div");
  row.className = "rule";
  row.innerHTML = `<label>Recipe<select required><option value="">Select recipe</option>${options}</select></label>
    <label>Min<input type="number" min="${tier.minimum_skill_level}" max="${tier.maximum_skill_level}" required></label>
    <label>Max<input type="number" min="${tier.minimum_skill_level}" max="${tier.maximum_skill_level}" required></label>
    <label>Gain<input type="number" min="1" max="9007199254740991" required></label>
    <button type="button" aria-label="Remove rule">${icon("close")}</button>`;
  row.querySelector("button").onclick = () => {
    row.remove();
    $("add-rule").disabled = false;
    resetRoute();
  };
  $("rules").append(row);
  row.querySelector("select").focus();
  $("add-rule").disabled = $("rules").childElementCount >= 128;
}
$("add-rule").onclick = addRule;
scenario.oninput = resetRoute;
scenario.onsubmit = event => {
  event.preventDefault();
  const current_skill = scenario.elements.current_skill.valueAsNumber;
  const target_skill = scenario.elements.target_skill.valueAsNumber;
  const rules = [...$("rules").children].map(row => {
    const [min_skill, max_skill, skill_gain] = [...row.querySelectorAll("input")].map(el => el.valueAsNumber);
    return {recipe_id: Number(row.querySelector("select").value), min_skill, max_skill, skill_gain};
  });
  if (!rules.length && target_skill > current_skill) {
    $("route").innerHTML = '<p class="empty warning">Add a skill rule to plan a conditional route.</p>';
    $("add-rule").focus();
    return;
  }
  load("/levelling/route", {current_skill, target_skill, rules}, data => routeResult(data, recipes));
  $("route").scrollIntoView({block:"nearest"});
};

async function configureTier() {
  resetRoute();
  if (tier) return;
  pending = new AbortController();
  const {signal} = pending;
  scenario.querySelectorAll("button, input").forEach(el => el.disabled = true);
  $("bounds").textContent = "Checking skill limits…";
  try {
    const data = await request("/levelling", signal);
    if (signal.aborted) return;
    const {minimum_skill_level: min, maximum_skill_level: max} = data;
    if (min == null || max == null) {
      $("bounds").textContent = "Skill limits unavailable. Planning is disabled.";
      return;
    }
    tier = data;
    $("bounds").textContent = `Skill range · ${min}–${max}`;
    for (const input of scenario.querySelectorAll("input")) {
      input.min = min;
      input.max = max;
      input.value = input.name === "current_skill" ? min : max;
    }
    scenario.querySelectorAll("button, input").forEach(el => el.disabled = false);
  } catch (error) {
    if (!signal.aborted) failure($("bounds"), error, configureTier);
  }
}

function refresh() {
  if (page === "recipes") quote();
  if (page === "shopping") priceCart();
  if (page === "levelling") scenario.requestSubmit();
}
$("refresh").onclick = refresh;

function navigate() {
  cancel();
  $("notice").replaceChildren();
  const pages = ["recipes", "shopping", "levelling"];
  page = pages.find(key => location.hash === "#" + key) || "recipes";
  for (const key of pages) {
    $(key).hidden = page !== key;
    document.querySelector(`nav a[href="#${key}"]`).setAttribute("aria-current", page === key ? "page" : "false");
  }
  $("refresh").hidden = page === "levelling";
  if (page === "recipes") {
    if (selected == null) selectRecipe(recipes.keys().next().value);
    else quote();
  }
  if (page === "shopping") renderCart();
  if (page === "levelling") configureTier();
  window.scrollTo(0, 0);
}

async function start() {
  $("startup").textContent = "Loading recipes…";
  try {
    const catalogue = await request("/recipes");
    $("region").textContent = catalogue.region.toUpperCase();
    const categories = catalogue.categories.filter(category => category.recipes.length);
    for (const {category_name} of categories) {
      $("category").add(new Option(category_name, category_name));
    }
    // Lead with flasks and potions while keeping all categories searchable.
    const rank = name => /flasks/i.test(name) ? 0 : /potions/i.test(name) ? 1 : 2;
    categories.sort((a, b) => rank(a.category_name) - rank(b.category_name));
    for (const {category_name, recipes: entries} of categories) {
      for (const r of entries) {
        if (!recipes.has(r.recipe_id)) {
          recipes.set(r.recipe_id, {...r, category: category_name, categories: []});
        }
        recipes.get(r.recipe_id).categories.push(category_name);
      }
    }
    if (!recipes.size) throw new Error("The catalogue contains no recipes.");
    $("startup").hidden = true;
    window.addEventListener("hashchange", navigate);
    navigate();
  } catch (error) {
    $("market").textContent = "Catalogue unavailable";
    failure($("startup"), error, start);
  }
}

start();
