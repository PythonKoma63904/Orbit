// "What can I get for €X?" (wave 3) — pure, Node-tested (tests/js/budget.test.mjs).
// Greedy by ascending price maximizes the NUMBER of games inside the budget
// (swapping any picked game for a costlier unpicked one never fits more).
export function pickHaul(items, budgetCents) {
  const pool = (items || []).filter((i) => i && i.cents > 0)
    .slice().sort((a, b) => a.cents - b.cents);
  const picked = [];
  let total = 0;
  for (const it of pool) {
    if (total + it.cents > budgetCents) break;
    picked.push(it);
    total += it.cents;
  }
  return { picked, totalCents: total, leftCents: budgetCents - total };
}
