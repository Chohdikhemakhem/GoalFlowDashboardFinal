function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function displayValue(value) {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) return `${value.length} élément${value.length > 1 ? "s" : ""}`;
  if (isRecord(value)) return JSON.stringify(value);
  return String(value);
}

export function normalizeScoreBreakdown(breakdown) {
  if (!isRecord(breakdown)) return [];

  return Object.entries(breakdown).map(([key, value]) => {
    const item = isRecord(value) ? value : null;
    const missing = item ? item.missing === true : value === null || value === undefined;
    const contribution = item ? Number(item.contribution) : Number.NaN;

    return {
      key,
      raw: displayValue(item ? (item.raw ?? value) : value),
      normalized: displayValue(item?.normalized),
      weight: Number(item?.weight),
      contribution,
      missing,
    };
  });
}

export function scoreBreakdownMaxContribution(entries) {
  return Math.max(...entries.map((entry) => Math.abs(entry.contribution)).filter(Number.isFinite), 1);
}
