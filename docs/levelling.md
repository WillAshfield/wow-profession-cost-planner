# Midnight Alchemy levelling evidence

**Decision.** Use Blizzard's reported tier bounds to validate goals. The goal check leaves
craft estimates unknown for every positive skill gap. The separate
[route planner](../README.md#conditional-levelling-routes) accepts explicit user assumptions
and labels every result as conditional. The audit supplies no default recipe rules.

## Sources and observations

The [Blizzard Game Data API reference](https://community.developer.battle.net/documentation/world-of-warcraft/game-data-apis)
lists the Profession API endpoints. Its
[published endpoint descriptions](https://community.developer.battle.net/api/pages/content/documentation/world-of-warcraft/game-data-apis.json)
describe tier and recipe retrieval but do not specify a skill-up formula.

During the Milestone 6 audit on 29 December 2026 UTC, the application followed the profession
index to Alchemy, then followed that profession's Midnight Alchemy tier reference. It used
`static-eu` and `en_GB`, checked all 56 distinct recipe IDs in 12 categories and validated each
returned ID. These are observations from that survey. The application discovers the IDs and
limits on each catalogue refresh.

| Source | Evidence | Use in the planner |
| --- | --- | --- |
| Skill tier | `minimum_skill_level` was 1 and `maximum_skill_level` was 100. | Check goals against the reported interval. A move from 1 to 100 requires 99 points. |
| Tier recipe references | Entries contained a key, ID and name. | Validate membership. Category membership and list order do not establish unlock levels. |
| Recipe details | All 56 normalized. 39 reported reagents, 44 had modified crafting slots and 11 had descriptions. These groups overlap. | Price reported reagents. Avoid inferring skill progression from materials, optional slot order or prose. |
| Structured skill-up data | No reviewed recipe specified skill gain per operation, difficulty transitions or skill-up probabilities. | A positive skill-point gap has no verified craft count. |

The survey covers these regional static documents. It does not rule out other Blizzard
sources or future changes. The planner preserves `crafted_quantity` where supplied as recipe
output metadata. That quantity cannot establish skill points earned.

## Repeat the audit

This command makes live requests. Use an activated project environment with
`BLIZZARD_CLIENT_ID` and `BLIZZARD_CLIENT_SECRET` already supplied as runtime environment
variables. The command disables local dotenv loading and checks the EU region and `en_GB`
locale. It makes three static discovery calls and one sequential detail request per distinct
catalogue ID, plus OAuth. It never requests auctions.

```bash
python -m app.audit_levelling
```

The JSON report includes tier bounds, catalogue retrieval time in UTC, the count checked,
and whether the tier or particular recipes need another review. The audit compares field names
and types, including nested records, against the
[reviewed shapes](../app/domain/levelling_audit.py). It also recognizes the optional category
ID and fixed or ranged crafted quantities supported by earlier milestones.

| Exit code | Interpretation |
| --- | --- |
| 0 | The survey finished with known field shapes and both limits. `skill_up_data_unverified` still applies. |
| 1 | Configuration, authentication, transport or normalization failed. No partial report is published. |
| 2 | Review the report for missing limits, an empty catalogue, unexpected fields or changed types. |

The check flags additions and type changes. Optional fields may be absent. It cannot detect
changes in the meaning of existing fields or interpret free text. Review official documentation
and the affected documents before accepting a new field. Keep credentials and raw documents
out of reports.

## What remains unknown

For route optimisation, verify which recipes a character can use at a given skill, how many
points each successful skill-up grants, and whether the chance varies with skill or other
conditions. Record the source, applicable game version and boundary behaviour for each rule.
Cost per craft alone cannot rank routes by expected cost per skill point.

To estimate costs without progression assumptions, use the recipe and shopping-list endpoints
with explicit craft counts. To compare hypothetical routes, supply eligibility intervals and
fixed gains for each recipe. The resulting minimum applies only to those assumptions, the
reported reagents and the available commodity supply.
