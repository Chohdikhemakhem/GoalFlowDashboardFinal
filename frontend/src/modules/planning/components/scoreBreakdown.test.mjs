import assert from "node:assert/strict";
import test from "node:test";
import { normalizeScoreBreakdown, scoreBreakdownMaxContribution } from "./scoreBreakdownData.js";

test("normalise une décomposition complète sans modifier les contributions", () => {
  const entries = normalizeScoreBreakdown({
    dpd: { raw: 12, normalized: 0.4, weight: 0.25, contribution: 10, missing: false },
  });

  assert.equal(entries.length, 1);
  assert.deepEqual(entries[0], {
    key: "dpd", raw: "12", normalized: "0.4", weight: 0.25, contribution: 10, missing: false,
  });
  assert.equal(scoreBreakdownMaxContribution(entries), 10);
});

test("accepte une liste vide ou une réponse API incomplète", () => {
  assert.deepEqual(normalizeScoreBreakdown({}), []);
  assert.deepEqual(normalizeScoreBreakdown(null), []);
  assert.deepEqual(normalizeScoreBreakdown(undefined), []);
});

test("conserve un élément null comme donnée manquante sans planter", () => {
  const [entry] = normalizeScoreBreakdown({ schedule_due_date: null });
  assert.equal(entry.missing, true);
  assert.equal(entry.raw, "—");
});

test("conserve les valeurs primitives réellement renvoyées par l’API Planning", () => {
  const entries = normalizeScoreBreakdown({
    dpd: 12,
    schedule_due_date: null,
    candidates: [{ code: "PAR30_RISK_P1" }],
  });

  assert.equal(entries[0].raw, "12");
  assert.equal(entries[1].missing, true);
  assert.equal(entries[2].raw, "1 élément");
});

test("accepte les objets sans champ missing ou avec missing à null", () => {
  const entries = normalizeScoreBreakdown({
    dpd: { raw: 5, contribution: 3 },
    rate: { raw: 75, missing: null },
  });

  assert.equal(entries[0].missing, false);
  assert.equal(entries[1].missing, false);
});
