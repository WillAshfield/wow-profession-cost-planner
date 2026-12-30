// CL1 is a bounded, single-line data format. All prices come from one API result.
const maxBytes = 30000;

function nameField(name) {
  if (!name || /[|\x00-\x1f\x7f]/.test(name)) throw new Error("Unsupported name in plan.");
  const value = encodeURIComponent(name);
  if (value.length > 384) throw new Error("Name too long for the addon.");
  return value;
}

export function planCode(data) {
  const route = data.conditional === true;
  const list = route ? data.shopping_list : data;
  const lines = [
    ["CL1", list.region, list.auction_snapshot_fetched_at, route ? "R" : "L",
      list.availability, list.known_subtotal_copper],
  ];
  for (const row of list.reagents) {
    lines.push(["M", row.item_id, row.required_quantity, row.fulfilled_quantity,
      row.known_subtotal_copper, nameField(row.item_name)]);
  }
  if (route) {
    for (const step of data.steps) {
      lines.push(["S", step.skill_before, step.skill_after, step.cost_copper,
        nameField(step.recipe_name)]);
    }
  } else {
    for (const recipe of list.recipes || [list]) {
      lines.push(["C", recipe.crafts, recipe.has_reagents === false ? 0 : 1,
        nameField(recipe.recipe_name)]);
    }
  }
  const code = lines.map(line => line.join(",")).join(";") + ";END";
  if (code.length > maxBytes || lines.length > 601 ||
      lines.some(line => line.some(value => typeof value === "bigint"))) {
    throw new Error("Plan too large for one import. Try a smaller selection.");
  }
  return code;
}

export function offerExport(panel, data) {
  if (!(data.shopping_list ?? data).reagents?.length) return;
  const button = document.createElement("button");
  button.className = "secondary export";
  button.textContent = "Export to WoW";
  button.onclick = () => {
    const dialog = document.getElementById("export");
    const field = dialog.querySelector("textarea");
    const status = dialog.querySelector("[role=status]");
    const copy = dialog.querySelector(".primary");
    try {
      field.value = planCode(data);
      field.hidden = copy.hidden = false;
      status.textContent = data.conditional
        ? "Conditional route based on your supplied skill rules."
        : data.availability === "full" ? "Prices are a snapshot." : "Incomplete pricing. Total unknown.";
      copy.onclick = async () => {
        field.select();
        try {
          await navigator.clipboard.writeText(field.value);
          status.textContent = "Copied. Paste into the addon’s import box.";
        } catch {
          status.textContent = "Select the code and press Ctrl+C or Command+C.";
        }
      };
    } catch (error) {
      status.textContent = error.message;
      field.value = "";
      field.hidden = copy.hidden = true;
    }
    dialog.showModal();
    if (!field.hidden) field.select();
  };
  panel.append(button);
}
