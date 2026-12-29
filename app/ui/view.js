// All markup comes from these templates. Escape catalogue and API text at insertion.
export const escapeText = value => String(value).replace(/[&<>"']/g, c => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
})[c]);

const paths = {
  book: "M12 6Q7 3 2 5v15q5-2 10 1 5-3 10-1V5q-5-2-10 1v15",
  basket: "M2 10h20l-3 11H5L2 10Zm4 0 4-7m8 7-4-7M9 14v3m6-3v3",
  route: "M7 6a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0ZM7 6h10a3 3 0 0 1 0 6H7a3 3 0 0 0 0 6h10m5 0a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Z",
  globe: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM2 12h20M12 2q-9 10 0 20 9-10 0-20Z",
  help: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM9 9a3 3 0 1 1 4 3q-1 .4-1 2m0 3v.2",
  star: "m12 2 3.2 6.4 7 1-5.1 5 .9 7-6-3.3-6.3 3.3 1.2-7-5.1-5 7-1Z",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6",
  refresh: "M20 10a8.5 8.5 0 0 0-15-4L3 9m0-6v6h6m-5 5a8.5 8.5 0 0 0 15 4l2-3m0 6v-6h-6",
  arrow: "M3 12h18m-6-6 6 6-6 6",
  down: "m6 9 6 6 6-6", right: "m9 6 6 6-6 6", minus: "M5 12h14",
  plus: "M5 12h14M12 5v14", close: "M6 6l12 12M6 18 18 6",
  check: "m4 12 5 5L20 6", list: "M9 5h12M9 12h12M9 19h12M3 5h1m-1 7h1m-1 7h1",
  coins: "M3 7a7 3 0 1 0 14 0 7 3 0 1 0-14 0Zm0 0v9q0 3 6 3M3 12q0 2 5 2m9-7v2m5 7a5 5 0 1 1-10 0 5 5 0 1 1 10 0Z"
};

export const icon = name =>
  `<svg class="icon icon-${name}" aria-hidden="true" viewBox="0 0 24 24"><path d="${paths[name]}"/></svg>`;

// Decorative artwork only. Never use an illustration to infer game data.
function art(index) {
  return `<span class="art x${index % 4} y${Math.floor(index / 4)}" aria-hidden="true"></span>`;
}

export function recipeArt(recipe) {
  const name = recipe.recipe_name;
  if (/stone|gem|rock/i.test(name)) return art(13);
  if (/appendix|decor|recraft/i.test(recipe.category)) return art(15);
  if (/blood|health|zeal/i.test(name)) return art(0);
  if (/magister|void|nostrum/i.test(name)) return art(2);
  if (/mana|resistance/i.test(name)) return art(1);
  if (/sun|light/i.test(name)) return art(7);
  return art(recipe.recipe_id % 8);
}

function materialArt(name) {
  if (/lotus|flower/i.test(name)) return art(8);
  if (/herb|leaf/i.test(name)) return art(9);
  if (/vial|bottle/i.test(name)) return art(12);
  if (/light|dust|energy/i.test(name)) return art(14);
  return art(13);
}

export function money(copper) {
  if (copper == null) return "Unknown";
  const n = BigInt(copper);
  const amounts = [n / 10000n, n / 100n % 100n, n % 100n];
  return `<span class="money">${amounts.map((value, i) => {
    const unit = ["gold", "silver", "copper"][i];
    return `<span>${value.toLocaleString("en-GB")}<i class="${unit}" aria-hidden="true"></i><span class="sr"> ${unit} </span></span>`;
  }).join("")}</span>`;
}

export function quantity(id, count, label) {
  return `<div class="stepper" data-id="${id}">
    <button type="button" aria-label="Decrease ${escapeText(label)}" data-step="-1" ${count <= 1 ? "disabled" : ""}>${icon("minus")}</button>
    <input type="number" min="1" max="9007199254740991" required value="${count}" aria-label="${escapeText(label)}">
    <button type="button" aria-label="Increase ${escapeText(label)}" data-step="1">${icon("plus")}</button>
  </div>`;
}

function material(row) {
  const full = row.availability === "full";
  const levels = row.price_levels_used.map(level =>
    `<div class="row"><span>${level.quantity_taken} × ${money(level.unit_price_copper)}</span>
       ${money(level.subtotal_copper)}</div>`).join("");
  return `<details>
    <summary class="material">
      <span class="item">${materialArt(row.item_name)}<span>${escapeText(row.item_name)}
        ${full ? "" : `<small class="warning">Missing ${row.missing_quantity} of ${row.required_quantity}</small>`}</span></span>
      <span>${row.required_quantity}</span>
      <span>${row.fulfilled_quantity ? money(row.known_subtotal_copper) : "Unavailable"}
        ${row.availability === "partial" ? "<small>Available only</small>" : ""}</span>
      ${icon("down")}
    </summary>
    <div class="breakdown">
      <div class="row"><strong>Quantity × unit price</strong><strong>Subtotal</strong></div>
      ${levels || "No supply in this snapshot."}
    </div>
  </details>`;
}

export function estimate(data, title = "Reagents") {
  const full = data.availability === "full";
  const absent = data.recipes?.filter(r => !r.has_reagents).map(r => escapeText(r.recipe_name)) || [];
  const warnings = absent.length ? `<p class="warning">No reagents reported for ${absent.join(", ")}.</p>` : "";
  if (!data.reagents.length) {
    return `<div class="empty"><h3>Cost unknown</h3>${warnings || "<p>Blizzard reports no reagents for this recipe.</p>"}</div>`;
  }
  return `<div class="materials">
    <div class="row"><h2>${title}</h2>
      ${full ? `<span class="available">${icon("check")} All available</span>` : '<span class="warning">Incomplete estimate</span>'}
    </div>
    ${warnings}
    <div class="material labels"><span>Reagent</span><span>Qty</span><span>Cost</span></div>
    ${data.reagents.map(material).join("")}
    <div class="total row"><strong>${icon("coins")}${full ? "Estimated cost" : "Available subtotal"}</strong>
      ${data.availability === "unavailable" ? "No supply" : money(full ? data.total_cost_copper : data.known_subtotal_copper)}
    </div>
    ${full ? "" : '<p class="warning">Total unknown. The subtotal covers available quantities only.</p>'}
  </div>`;
}

const outcomes = {
  optimal: "Cheapest route",
  target_reached: "Target reached. No more crafts needed.",
  missing_skill_bounds: "Blizzard has not reported both skill limits.",
  no_skill_path: "No sequence reaches the target. Check your skill ranges and gains.",
  missing_reagents: "Every path needs a recipe with unreported reagents.",
  insufficient_supply: "No complete route can be purchased with this supply.",
  search_limit_reached: "Search limit reached. Try a smaller goal or fewer alternatives."
};

export function routeResult(data, recipes) {
  const excluded = data.recipes_without_reagents.map(id => escapeText(recipes.get(id).recipe_name));
  const steps = data.steps.map(step => `<li>
    <span>${step.skill_before} → ${step.skill_after}</span>
    <span>${escapeText(step.recipe_name)}</span>${money(step.cost_copper)}</li>`).join("");
  return `<div class="padded">
    <span class="badge">Conditional · Your rules</span>
    <h3>${outcomes[data.status]}</h3>
    ${excluded.length ? `<p class="warning">Excluded for missing reagents · ${excluded.join(", ")}</p>` : ""}
    ${data.total_crafts === null ? "" : `<div class="row"><strong>${data.total_crafts} craft${data.total_crafts === 1 ? "" : "s"}</strong>${money(data.total_cost_copper)}</div>`}
    ${steps ? `<ol>${steps}</ol>` : ""}
  </div>${data.shopping_list ? estimate(data.shopping_list, "Route shopping list") : ""}`;
}
