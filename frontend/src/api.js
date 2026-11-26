const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ||
  `${window.location.protocol}//${window.location.hostname}:8000/api/v1`;

let refreshInFlight = null;
const inFlightGetRequests = new Map();
const sessionReadCache = new Map();
let sessionEpoch = 0;

function abortError() {
  const error = new Error("La requête a été annulée.");
  error.name = "AbortError";
  return error;
}

function sessionCacheKey(path) {
  return `${sessionEpoch}:${path}`;
}

function clearSessionReadCache() {
  sessionEpoch += 1;
  sessionReadCache.clear();
}

function requestSessionCached(path) {
  const key = sessionCacheKey(path);
  if (sessionReadCache.has(key)) {
    return Promise.resolve(sessionReadCache.get(key));
  }
  return request(path).then((data) => {
    if (sessionCacheKey(path) === key) {
      sessionReadCache.set(key, data);
    }
    return data;
  });
}

function cleanParams(params) {
  if (!params || typeof params !== "object") return "";
  const usp = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null) continue;
    if (typeof value === "string" && value.trim() === "") continue;
    if (typeof value === "number" && !Number.isFinite(value)) continue;
    usp.append(key, String(value));
  }
  return usp.toString();
}

function parseDownloadFilename(response, fallbackName) {
  const disposition = response.headers.get("Content-Disposition") || response.headers.get("content-disposition") || "";
  const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8Match?.[1]) {
    return decodeURIComponent(utf8Match[1]);
  }
  const simpleMatch = disposition.match(/filename="?([^"]+)"?/i);
  if (simpleMatch?.[1]) {
    return simpleMatch[1];
  }
  return fallbackName;
}

async function downloadBinary(path, fallbackErrorMessage, fallbackName) {
  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      credentials: "include",
    });
  } catch {
    throw new Error("Impossible de contacter le serveur de rapports (connexion/API).");
  }
  if (response.status === 401) {
    const refreshResponse = await tryRefresh().catch(() => null);
    if (refreshResponse?.ok) {
      response = await fetch(`${API_BASE_URL}${path}`, {
        credentials: "include",
      });
    }
  }
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error?.detail?.message || fallbackErrorMessage);
  }
  return {
    blob: await response.blob(),
    filename: parseDownloadFilename(response, fallbackName),
  };
}

async function tryRefresh() {
  if (!refreshInFlight) {
    refreshInFlight = fetch(`${API_BASE_URL}/auth/refresh`, {
      method: "POST",
      credentials: "include",
    }).finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

async function requestNetwork(path, options = {}, retry = true) {
  const headers = new Headers(options.headers || {});
  if (options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      credentials: "include",
      headers,
    });
  } catch (error) {
    if (error?.name === "AbortError") throw error;
    const err = new Error("Erreur réseau : impossible de joindre le serveur. Réessayez.");
    err.code = "network_error";
    throw err;
  }

  if (response.status === 401 && retry && !path.startsWith("/auth/")) {
    const refreshResponse = await tryRefresh().catch(() => null);
    if (refreshResponse?.ok) {
      return requestNetwork(path, options, false);
    }
  }

  if (!response.ok) {
    const error = await response.json().catch(() => ({ detail: { message: response.statusText } }));
    const validationMessage = Array.isArray(error.detail)
      ? error.detail.map((item) => item?.msg).filter(Boolean).join(" | ")
      : null;
    const err = new Error(error.detail?.message || validationMessage || "Request failed");
    err.status = response.status;
    err.code = error.detail?.code || "request_failed";
    err.detail = error.detail || null;
    throw err;
  }
  if ((options.method || "GET").toUpperCase() !== "GET") {
    clearSessionReadCache();
  }
  if (response.status === 204) return null;
  try {
    return await response.json();
  } catch {
    const err = new Error("Reponse inattendue du serveur.");
    err.status = response.status;
    err.code = "invalid_json_response";
    err.detail = null;
    throw err;
  }
}

function request(path, options = {}, retry = true) {
  const method = (options.method || "GET").toUpperCase();
  if (method !== "GET") {
    return requestNetwork(path, options, retry);
  }

  const headers = new Headers(options.headers || {});
  const key = `${sessionEpoch}:${API_BASE_URL}${path}:${JSON.stringify([...headers.entries()].sort())}`;
  let entry = inFlightGetRequests.get(key);
  if (!entry) {
    const controller = new AbortController();
    entry = { controller, subscribers: 0, settled: false, promise: null };
    entry.promise = requestNetwork(path, { ...options, signal: controller.signal }, retry)
      .finally(() => {
        entry.settled = true;
        if (inFlightGetRequests.get(key) === entry) inFlightGetRequests.delete(key);
      });
    inFlightGetRequests.set(key, entry);
  }

  if (options.signal?.aborted) return Promise.reject(abortError());

  return new Promise((resolve, reject) => {
    let finished = false;
    entry.subscribers += 1;
    const release = () => {
      if (finished) return false;
      finished = true;
      entry.subscribers -= 1;
      options.signal?.removeEventListener("abort", onAbort);
      return true;
    };
    const onAbort = () => {
      if (!release()) return;
      reject(abortError());
      if (!entry.settled && entry.subscribers === 0) {
        if (inFlightGetRequests.get(key) === entry) inFlightGetRequests.delete(key);
        entry.controller.abort();
      }
    };
    options.signal?.addEventListener("abort", onAbort, { once: true });
    entry.promise.then(
      (data) => {
        if (release()) resolve(data);
      },
      (error) => {
        if (release()) reject(error);
      },
    );
  });
}

function waitBeforeRetry(delay, signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(abortError());
      return;
    }

    const timer = window.setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, delay);
    const onAbort = () => {
      window.clearTimeout(timer);
      signal.removeEventListener("abort", onAbort);
      reject(abortError());
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

async function requestWithRetry(path, options = {}) {
  const maxAttempts = 4;
  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    try {
      return await request(path, options);
    } catch (error) {
      const retryable =
        error?.code === "network_error" ||
        [500, 502, 503, 504].includes(error?.status);
      if (!retryable || attempt === maxAttempts - 1 || options.signal?.aborted) {
        throw error;
      }
      await waitBeforeRetry(500 * (2 ** attempt), options.signal);
    }
  }
}

export const api = {
  login: async (email, password) => {
    const user = await request("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) });
    clearSessionReadCache();
    return user;
  },
  logout: async () => {
    try {
      return await request("/auth/logout", { method: "POST" });
    } finally {
      clearSessionReadCache();
    }
  },
  me: () => request("/auth/me"),
  changePassword: (currentPassword, newPassword) => request("/auth/change-password", {
    method: "POST",
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
  }),
  metrics: (params) => request(`/metrics/daily?${cleanParams(params)}`),
  currentCredits: (params) => request(`/metrics/current-credits?${cleanParams(params)}`),
  metricsSummary: (params) => request(`/metrics/summary?${cleanParams(params)}`),
  metricsCharts: (params) => request(`/metrics/charts?${cleanParams(params)}`),
  disbursementChart: (params) => request(`/metrics/disbursement-chart?${cleanParams(params)}`),
  outstandingChart: (params) => request(`/metrics/outstanding-chart?${cleanParams(params)}`),
  creditDetails: (contractNo) => request(`/metrics/credit-details/${encodeURIComponent(contractNo)}`),
  paymentDetails: (contractNo) => request(`/metrics/payment-details/${encodeURIComponent(contractNo)}`),
  snapshots: (params = {}) => request(`/metrics/snapshots?${cleanParams(params)}`),
  potentialRadiationSnapshots: (params = {}) => request(`/reports/potential-radiation/snapshots?${cleanParams(params)}`),
  closedMonths: () => request("/metrics/closed-months"),
  deleteSnapshots: (batchIds) => request("/imports/snapshots/delete", {
    method: "POST",
    body: JSON.stringify({ batch_ids: batchIds }),
  }),
  activeSnapshot: () => request("/metrics/active-snapshot"),
  portfolioPerformance: () => request("/metrics/portfolio-performance"),
  parReduction: (params = {}) => request(`/metrics/par-reduction?${cleanParams(params)}`),
  parReductionEvolution: (params = {}) => request(`/metrics/par-reduction/evolution?${cleanParams(params)}`),
  agencies: () => requestSessionCached("/lookups/agencies?limit=500"),
  agents: (agencyId) => requestSessionCached(`/lookups/agents?limit=500${agencyId ? `&agency_id=${agencyId}` : ""}`),
  sectors: () => requestSessionCached("/lookups/sectors"),
  features: () => request("/lookups/features"),
  moduleVisibility: () => request("/module-visibility"),
  updateModuleVisibility: (moduleKey, payload) => request(`/module-visibility/${encodeURIComponent(moduleKey)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  }),
  uploadLoans: (file) => {
    const body = new FormData();
    body.append("file", file);
    return request("/imports/loans", { method: "POST", body });
  },
  importBatches: () => request("/imports/batches"),
  deleteImportBatch: (id) => request(`/imports/batches/${id}`, { method: "DELETE" }),
  uploadCurrentState: (file) => {
    const body = new FormData();
    body.append("file", file);
    return request("/imports/current-state", { method: "POST", body });
  },
  uploadHistoricalMonth: (file, period, replaceExisting = false) => {
    const body = new FormData();
    body.append("file", file);
    body.append("period", period);
    body.append("replace_existing", String(Boolean(replaceExisting)));
    return request("/imports/historical", { method: "POST", body });
  },
  uploadSavingSnapshot: (file) => {
    const body = new FormData();
    body.append("file", file);
    return request("/imports/saving", { method: "POST", body });
  },
  savingBatches: () => request("/imports/saving/batches"),
  downloadSavingImportIssues: (id) => downloadBinary(`/imports/saving/batches/${id}/issues.xlsx`, "Impossible de telecharger le rapport MCR_SAVING.", "MCR_SAVING_anomalies.xlsx"),
  savingsSummary: () => request("/savings/summary"),
  savingsClients: (params = {}) => request(`/savings/clients?${cleanParams(params)}`),
  savingClientAccounts: (clientNumber) => request(`/savings/clients/${encodeURIComponent(clientNumber)}`),
  downloadSavingsExport: (params = {}) => downloadBinary(`/savings/export.xlsx?${cleanParams(params)}`, "Impossible de telecharger les comptes internes.", "comptes_internes.xlsx"),
  restructuredImportLogs: (params = {}) => request(`/imports/restructured-logs?${cleanParams(params)}`),
  restructuredImportLog: (id) => request(`/imports/restructured-logs/${id}`),
  previewRestructuredContracts: (file) => {
    const body = new FormData();
    body.append("file", file);
    return request("/imports/restructured-contracts/preview", {
      method: "POST",
      body,
    });
  },
  uploadRestructuredContracts: (file) => {
    const body = new FormData();
    body.append("file", file);
    return request("/imports/restructured-contracts", {
      method: "POST",
      body,
    });
  },
  uploadRestructuredSchedule: (file) => {
    const body = new FormData();
    body.append("file", file);
    return request("/imports/restructured-schedule", {
      method: "POST",
      body,
    });
  },
  restructuredPendingContracts: (params = {}) =>
    request(`/imports/restructured-pending?${cleanParams(params)}`),
  updateRestructuredPendingContract: (id, payload) =>
    request(`/imports/restructured-pending/${id}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  validateRestructuredPendingContract: (id) =>
    request(`/imports/restructured-pending/${id}/validate`, {
      method: "POST",
    }),
  validateAllRestructuredPendingContracts: () =>
    request("/imports/restructured-pending/validate-all", {
      method: "POST",
    }),
  resyncRestructuredPendingContracts: () =>
    request("/imports/restructured-pending/resync", { method: "POST" }),
  getRestructuredPendingContractsDiagnostics: () =>
    request("/imports/restructured-pending/diagnostics"),
  targets: (params = {}) => request(`/targets?${cleanParams(params)}`),
  createTarget: (payload) => request("/targets", { method: "POST", body: JSON.stringify(payload) }),
  updateTarget: (id, payload) => request(`/targets/${id}`, { method: "PUT", body: JSON.stringify(payload) }),
  deleteTarget: (id) => request(`/targets/${id}`, { method: "DELETE" }),
  previewObjectivesExcel: (file, period = {}) => {
    const body = new FormData();
    body.append("file", file);
    if (period.month) body.append("month", String(period.month));
    if (period.year) body.append("year", String(period.year));
    return request("/targets/import/preview", { method: "POST", body });
  },
  confirmObjectivesExcel: (file, mode, period = {}) => {
    const body = new FormData();
    body.append("file", file);
    body.append("mode", mode);
    if (period.month) body.append("month", String(period.month));
    if (period.year) body.append("year", String(period.year));
    return request("/targets/import/confirm", { method: "POST", body });
  },
  parReductionTargets: (params = {}) => request(`/par-reduction-targets?${cleanParams(params)}`),
  parReductionAgencySummary: (params = {}) => request(`/par-reduction-targets/agency-summary?${cleanParams(params)}`),
  createParReductionTarget: (payload) => request("/par-reduction-targets", { method: "POST", body: JSON.stringify(payload) }),
  updateParReductionTarget: (id, payload) => request(`/par-reduction-targets/${id}`, { method: "PUT", body: JSON.stringify(payload) }),
  deleteParReductionTarget: (id) => request(`/par-reduction-targets/${id}`, { method: "DELETE" }),
  users: () => requestSessionCached("/users?limit=500"),
  usersPage: (params = {}) => request(`/users?${cleanParams(params)}`),
  customAccessProfiles: () => request("/users/access-profiles"),
  createCustomAccessProfile: (payload) => request("/users/access-profiles", { method: "POST", body: JSON.stringify(payload) }),
  updateCustomAccessProfile: (id, payload) => request(`/users/access-profiles/${id}`, { method: "PUT", body: JSON.stringify(payload) }),
  deleteCustomAccessProfile: (id) => request(`/users/access-profiles/${id}`, { method: "DELETE" }),
  gpMcrAudit: () => request("/users/gp-mcr-audit"),
  previewGpDirectory: (file, agencyMappings = {}) => { const body = new FormData(); body.append("file", file); body.append("agency_mappings", JSON.stringify(agencyMappings)); return request("/users/gp-directory/preview", { method: "POST", body }); },
  confirmGpDirectory: (file, agencyMappings = {}) => { const body = new FormData(); body.append("file", file); body.append("agency_mappings", JSON.stringify(agencyMappings)); return request("/users/gp-directory/confirm", { method: "POST", body }); },
  agentMatricules: (params = {}) => request(`/users/agent-matricules?${cleanParams(params)}`),
  updateAgentMatricule: (agentId, payload) => request(`/users/agent-matricules/${agentId}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  }),
  activeGpAgents: (params = {}) => request(`/users/gp-active?${cleanParams(params)}`),
  downloadActiveGpExcel: (params = {}) => downloadBinary(
    `/users/gp-active/export.xlsx?${cleanParams(params)}`,
    "Échec du téléchargement de la liste des GP actifs.",
    "Liste_GP_Actifs.xlsx",
  ),
  createActiveGp: (payload) => request("/users/gp-active", { method: "POST", body: JSON.stringify(payload) }),
  updateActiveGp: (agentId, payload) => request(`/users/gp-active/${agentId}`, { method: "PUT", body: JSON.stringify(payload) }),
  deactivateActiveGp: (agentId, payload) => request(`/users/gp-active/${agentId}/deactivate`, { method: "POST", body: JSON.stringify(payload) }),
  reactivateActiveGp: (agentId, payload) => request(`/users/gp-active/${agentId}/reactivate`, { method: "POST", body: JSON.stringify(payload) }),
  agentLifecyclePreview: () => request("/users/agent-lifecycle-sync/preview"),
  creditReconciliationBatches: () => request("/credit-reconciliation/batches"),
  creditReconciliationPreview: (params = {}) => request(`/credit-reconciliation/preview?${cleanParams(params)}`),
  downloadCreditReconciliation: (params = {}) => downloadBinary(
    `/credit-reconciliation/export.xlsx?${cleanParams(params)}`,
    "Échec de l’export du contrôle des affectations.",
    "credit_assignment_reconciliation.xlsx",
  ),
  retireAgentsFromCurrentState: (payload) => request("/users/agent-lifecycle-sync/retire", {
    method: "POST",
    body: JSON.stringify(payload),
  }),
  deleteMissingGpMcrAccounts: (accountIds) =>
    request("/users/gp-mcr-audit/missing-accounts", {
      method: "DELETE",
      body: JSON.stringify({ account_ids: accountIds }),
    }),
  loginAudit: (params = {}) => request(`/users/login-audit?${cleanParams(params)}`),
  taegPeriods: () => request("/taeg/periods"),
  taegDashboard: (params = {}) => request(`/taeg/dashboard?${cleanParams(params)}`),
  taegDetails: (params = {}) => request(`/taeg/details?${cleanParams(params)}`),
  taegMonthlyHistoryPeriods: () => request("/taeg/monthly-history/periods"),
  taegMonthlyHistory: (params = {}) => request(`/taeg/monthly-history?${cleanParams(params)}`),
  taegSectors: () => request("/taeg/sectors"),
  taegAcmRateVersions: () => request("/taeg/acm-rate-versions"),
  taegAcmRateVersion: (versionId) => request(`/taeg/acm-rate-versions/${versionId}`),
  createTaegAcmRateVersion: (payload) => request("/taeg/acm-rate-versions", { method: "POST", body: JSON.stringify(payload) }),
  updateTaegAcmRateVersion: (versionId, payload) => request(`/taeg/acm-rate-versions/${versionId}`, { method: "PUT", body: JSON.stringify(payload) }),
  createTaegSector: (payload) => request("/taeg/sectors", { method: "POST", body: JSON.stringify(payload) }),
  updateTaegSector: (id, payload) => request(`/taeg/sectors/${id}`, { method: "PUT", body: JSON.stringify(payload) }),
  deleteTaegSector: (id) => request(`/taeg/sectors/${id}`, { method: "DELETE" }),
  taegCategoryMappings: () => request("/taeg/category-mappings"),
  upsertTaegCategoryMapping: (payload) => request("/taeg/category-mappings", { method: "PUT", body: JSON.stringify(payload) }),
  deleteTaegCategoryMapping: (id) => request(`/taeg/category-mappings/${id}`, { method: "DELETE" }),
  createUser: (payload) => request("/users", { method: "POST", body: JSON.stringify(payload) }),
  updateUser: (id, payload) => request(`/users/${id}`, { method: "PUT", body: JSON.stringify(payload) }),
  deleteUser: (id) => request(`/users/${id}`, { method: "DELETE" }),
  setUserStatus: (id, isActive) => request(`/users/${id}/status`, { method: "PATCH", body: JSON.stringify({ is_active: isActive }) }),
  resetUserPassword: (id, temporaryPassword = "") => request(`/users/${id}/reset-password`, {
    method: "POST",
    body: JSON.stringify(temporaryPassword ? { temporary_password: temporaryPassword } : {}),
  }),
  autoCreateAgentUsers: () => request("/users/auto-create-agents", { method: "POST" }),
  provisionGpAccount: (agentName) => request("/users/gp-mcr-audit/provision-account", {
    method: "POST",
    body: JSON.stringify({ agent_name: agentName }),
  }),
  batchProvisionGpAccounts: (agentNames) => request("/users/gp-mcr-audit/provision-accounts", {
    method: "POST",
    body: JSON.stringify({ agent_names: agentNames }),
  }),
  bonusRules: () => request("/bonus/rules"),
  createBonusRule: (payload) => request("/bonus/rules", { method: "POST", body: JSON.stringify(payload) }),
  formulaHelp: () => request("/bonus/formula-help"),
  calculateBonus: (payload) => request("/bonus/calculate", { method: "POST", body: JSON.stringify(payload) }),
  downloadReport: async (type, params) => (
    downloadBinary(
      `/reports/metrics.${type}?${cleanParams(params)}`,
      "Echec du telechargement du rapport.",
      `microcred_metrics.${type}`,
    ).then((result) => result.blob)
  ),
  downloadLoginAudit: async (format, params = {}) => (
    downloadBinary(
      `/users/login-audit.${format}?${cleanParams(params)}`,
      "Echec du telechargement du rapport d'audit.",
      `login_audit.${format}`,
    ).then((result) => result.blob)
  ),
  downloadPortfolioReport: async (format, params) => (
    downloadBinary(
      `/reports/portfolio.${format}?${cleanParams(params)}`,
      "Portfolio report export failed",
      `microcred_portfolio.${format}`,
    ).then((result) => result.blob)
  ),
  restructuredKpis: (params = {}) =>
    request(`/credits-restructures/kpis?${cleanParams(params)}`),
  restructuredQualityChart: (params = {}) =>
    request(`/credits-restructures/charts/quality-by-agency?${cleanParams(params)}`),
  restructuredConsecutiveChart: (params = {}) =>
    request(`/credits-restructures/charts/repartition-consecutives?${cleanParams(params)}`),
  restructuredContracts: (params = {}) =>
    request(`/credits-restructures/contrats?${cleanParams(params)}`),
  orphanedPortfolio: (params = {}, options = {}) =>
    requestWithRetry(`/credits-restructures/orphelines?${cleanParams(params)}`, options),
  firstInstallmentUnpaid: (params = {}, options = {}) =>
    requestWithRetry(`/credits-restructures/premiere-echeance-impayee?${cleanParams(params)}`, options),
  downloadOrphanedPortfolioExport: (params = {}) => downloadBinary(
    `/credits-restructures/orphelines/export.xlsx?${cleanParams(params)}`,
    "Echec du telechargement du rapport des credits orphelins.",
    "credits_orphelins.xlsx",
  ),
  downloadFirstInstallmentUnpaidExport: (params = {}) => downloadBinary(
    `/credits-restructures/premiere-echeance-impayee/export.xlsx?${cleanParams(params)}`,
    "Echec du telechargement du rapport des premieres echeances impayees.",
    "premiere_echeance_impayee.xlsx",
  ),
  downloadRestructuredContractsExport: (params = {}) => downloadBinary(
    `/credits-restructures/contrats/export.xlsx?${cleanParams(params)}`,
    "Echec du telechargement du rapport restructure.",
    "detail_contrats_restructures.xlsx",
  ),
  downloadTaegReport: (params = {}) => downloadBinary(
    `/taeg/export.xlsx?${cleanParams(params)}`,
    "Echec du telechargement du rapport TAEG.",
    "TAEG_export.xlsx",
  ),
  downloadTaegDetailsExport: (params = {}) => downloadBinary(
    `/taeg/details/export.xlsx?${cleanParams(params)}`,
    "Echec du telechargement de la liste detaillee des credits TAEG.",
    "TAEG_Liste_Detaillee_Credits.xlsx",
  ),
  planningDashboard: (params = {}, options = {}) => request(`/planning/dashboard?${cleanParams(params)}`, options),
  planningItems: (params = {}, options = {}) => request(`/planning/items?${cleanParams(params)}`, options),
  planningItem: (contractNo, params = {}, options = {}) => request(`/planning/items/${encodeURIComponent(contractNo)}?${cleanParams(params)}`, options),
  planningHistory: (contractNo, options = {}) => request(`/planning/history/${encodeURIComponent(contractNo)}`, options),
  planningDao: (params = {}, options = {}) => request(`/planning/dao?${cleanParams(params)}`, options),
  planningDaoDetail: (dao, params = {}, options = {}) => request(`/planning/dao/${encodeURIComponent(dao)}?${cleanParams(params)}`, options),
  planningActions: (params = {}, options = {}) => request(`/planning/actions?${cleanParams(params)}`, options),
  planningGeography: (options = {}) => request("/planning/geography", options),
  planningActionRules: (options = {}) => request("/planning/action-rules", options),
  planningAlertConfig: (params = {}, options = {}) => request(`/planning/alerts/config?${cleanParams(params)}`, options),
  updatePlanningAlertConfig: (payload) => request("/planning/alerts/config", { method: "PUT", body: JSON.stringify(payload) }),
  planningMonths: (options = {}) => request("/planning/months", options),
  planningCurrentMonth: (params = {}, options = {}) => request(`/planning/months/current?${cleanParams(params)}`, options),
  selectPlanningMonthItem: (payload) => request("/planning/months/current/select-week", { method: "POST", body: JSON.stringify(payload) }),
  downloadPlanningMonth: (params = {}) => downloadBinary(`/planning/months/current/export.xlsx?${cleanParams(params)}`, "Échec de l’export mensuel.", "planning_mois.xlsx"),
  planningWeeks: (params = {}, options = {}) => request(`/planning/weeks?${cleanParams(params)}`, options),
  planningCurrentWeek: (params = {}, options = {}) => request(`/planning/weeks/current?${cleanParams(params)}`, options),
  generatePlanningWeek: (payload) => request("/planning/weeks/generate", { method: "POST", body: JSON.stringify(payload) }),
  downloadPlanningWeek: (params = {}) => downloadBinary(`/planning/weeks/current/export.xlsx?${cleanParams(params)}`, "Échec de l’export hebdomadaire.", "planning_semaine.xlsx"),
  planningCalendar: (params = {}, options = {}) => request(`/planning/calendar?${cleanParams(params)}`, options),
  planningCalendarTeam: (params = {}, options = {}) => request(`/planning/calendar/team?${cleanParams(params)}`, options),
  schedulePlanningWeekItem: (payload) => request("/planning/calendar/schedule", { method: "PUT", body: JSON.stringify(payload) }),
  createPlanningAction: (payload) => request("/planning/actions", { method: "POST", body: JSON.stringify(payload) }),
  updatePlanningAction: (id, payload) => request(`/planning/actions/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  cancelPlanningAction: (id) => request(`/planning/actions/${id}/cancel`, { method: "POST" }),
  createPlanningProspection: (payload) => request("/planning/prospections", { method: "POST", body: JSON.stringify(payload) }),
  updatePlanningProspection: (id, payload) => request(`/planning/prospections/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  missionOrders: (params = {}, options = {}) => request(`/mission-orders?${cleanParams(params)}`, options),
  missionOrder: (id, options = {}) => request(`/mission-orders/${id}`, options),
  completeMissionOrder: (id, payload) => request(`/mission-orders/${id}/complete`, { method: "PATCH", body: JSON.stringify(payload) }),
  updateMissionOrderLine: (orderId, lineId, payload) => request(`/mission-orders/${orderId}/lines/${lineId}`, { method: "PATCH", body: JSON.stringify(payload) }),
  validateMissionOrderLine: (orderId, lineId, payload) => request(`/mission-orders/${orderId}/lines/${lineId}/validation`, { method: "POST", body: JSON.stringify(payload) }),
  missionOrderLineAudit: (orderId, lineId, options = {}) => request(`/mission-orders/${orderId}/lines/${lineId}/audit`, options),
  missionOrderMatriculesReport: (options = {}) => request("/mission-orders/matricules/report", options),
  reconcileMissionOrderMatricules: () => request("/mission-orders/matricules/reconcile", { method: "POST" }),
  correctMissionOrderMatricule: (id, matricule) => request(`/mission-orders/matricules/${id}`, { method: "PUT", body: JSON.stringify({ matricule }) }),
  downloadMissionOrder: (id) => downloadBinary(`/mission-orders/${id}/download.docx`, "Échec du téléchargement de l'ordre de mission.", `ordre_mission_${id}.docx`),
  planningRules: (options = {}) => request("/planning/rules", options),
  updatePlanningRules: (payload) => request("/planning/rules", { method: "PUT", body: JSON.stringify(payload) }),
  planningRuleTests: (options = {}) => request("/planning/rules/tests", options),
  generatePlanning: (payload = {}) => request("/planning/generate", { method: "POST", body: JSON.stringify(payload) }),
  downloadPlanning: (params = {}) => downloadBinary(`/planning/export.xlsx?${cleanParams(params)}`, "Échec de l’export du planning.", "planning_dao.xlsx"),
  tegProducts: () => request("/teg/products"),
  tegRules: () => request("/teg/rules"),
  tegSimulate: (payload) =>
    request("/teg/simulate", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  tegSaveRules: (payload) =>
    request("/teg/rules", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
};
