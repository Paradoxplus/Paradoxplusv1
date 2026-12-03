const delay = ms => new Promise(resolve => setTimeout(resolve, ms));

function isFresh(entry, maxAgeMs, now) {
  return Boolean(entry && Number.isFinite(entry.createdTimestamp) &&
    now - entry.createdTimestamp >= 0 && now - entry.createdTimestamp <= maxAgeMs);
}

export async function findVerifiedAuditEntry(guild, type, predicate, maxAgeMs = 45000,
  { attempts = 7, retryDelayMs = 650, confirmDelayMs = 350 } = {}) {
  if (!guild || typeof guild.fetchAuditLogs !== "function" || typeof predicate !== "function") return null;
  for (let attempt = 0; attempt < attempts; attempt++) {
    if (attempt && retryDelayMs) await delay(retryDelayMs);
    try {
      const firstLogs = await guild.fetchAuditLogs({ type, limit: 20 });
      const candidate = [...firstLogs.entries.values()].find(entry =>
        entry.executorId && isFresh(entry, maxAgeMs, Date.now()) && predicate(entry));
      if (!candidate) continue;
      // A second independent API read must confirm the same audit entry, actor, target and time.
      if (confirmDelayMs) await delay(confirmDelayMs);
      const secondLogs = await guild.fetchAuditLogs({ type, limit: 20 });
      const confirmed = secondLogs.entries.get(candidate.id) ??
        [...secondLogs.entries.values()].find(entry => entry.id === candidate.id);
      if (!confirmed || confirmed.executorId !== candidate.executorId ||
          confirmed.targetId !== candidate.targetId ||
          !isFresh(confirmed, maxAgeMs, Date.now()) || !predicate(confirmed)) continue;
      return confirmed;
    } catch (error) {
      if (error?.code === 50013 || error?.code === 50001) return null;
      console.error("[ANTI-NUKE] Verified audit lookup failed (attempt " + (attempt + 1) + "/" + attempts + "):", error);
    }
  }
  return null;
}

export function findVerifiedAuditExecutor(guild, type, targetId, maxAgeMs = 45000, options) {
  return findVerifiedAuditEntry(guild, type, entry => entry.targetId === targetId, maxAgeMs, options);
}

export async function countVerifiedAuditActions(guild, type, executorId, windowMs, threshold = 3,
  { confirmDelayMs = 350 } = {}) {
  if (!guild || !executorId || typeof guild.fetchAuditLogs !== "function")
    return { confirmed: false, count: 0, entryIds: [] };
  try {
    const cutoff = Date.now() - windowMs;
    const matches = logs => [...logs.entries.values()].filter(entry =>
      entry.executorId === executorId && entry.createdTimestamp >= cutoff &&
      entry.createdTimestamp <= Date.now() + 2000);
    const first = matches(await guild.fetchAuditLogs({ type, limit: 50 }));
    if (first.length < threshold) return { confirmed: false, count: first.length, entryIds: first.map(x => x.id) };
    if (confirmDelayMs) await delay(confirmDelayMs);
    const second = matches(await guild.fetchAuditLogs({ type, limit: 50 }));
    const secondIds = new Set(second.map(entry => entry.id));
    const stable = first.filter(entry => secondIds.has(entry.id));
    return { confirmed: stable.length >= threshold, count: stable.length, entryIds: stable.map(x => x.id) };
  } catch (error) {
    console.error("[ANTI-NUKE] Double-read action count failed:", error);
    return { confirmed: false, count: 0, entryIds: [] };
  }
}

function categoryFor(action) {
  const value = String(action || "").toLowerCase();
  if (value.includes("permission") || value.includes("overwrite")) return "permissions";
  if (value.includes("channel")) return "channels";
  if (value.includes("role")) return "roles";
  if (value.includes("webhook")) return "webhooks";
  if (value.includes("bot")) return "bots";
  if (value.includes("guild") || value.includes("rename")) return "server-settings";
  return value || "other";
}

export function createDestructiveSignalTracker({
  windowMs = 12000, sameActionThreshold = 3, mixedCategoryThreshold = 2, maxActors = 1000
} = {}) {
  const windows = new Map();
  function record(guildId, actorId, action, now = Date.now()) {
    if (!guildId || !actorId || !action)
      return { triggered: false, count: 0, categories: [], reason: "invalid-signal" };
    const key = String(guildId) + ":" + String(actorId);
    const recent = (windows.get(key) || []).filter(item => now - item.at >= 0 && now - item.at <= windowMs);
    recent.push({ at: now, action: String(action), category: categoryFor(action) });
    windows.set(key, recent);
    if (windows.size > maxActors) {
      for (const [storedKey, items] of windows)
        if (!items.length || now - items[items.length - 1].at > windowMs * 5) windows.delete(storedKey);
    }
    const sameActionCount = recent.filter(item => item.action === String(action)).length;
    const categories = [...new Set(recent.map(item => item.category))];
    const repeatedAction = sameActionCount >= sameActionThreshold;
    const mixedActions = categories.length >= mixedCategoryThreshold && recent.length >= mixedCategoryThreshold;
    const triggered = repeatedAction || mixedActions;
    if (triggered) windows.delete(key);
    return { triggered, count: recent.length, categories,
      reason: repeatedAction ? "repeated-action" : mixedActions ? "mixed-categories" : "single-signal" };
  }
  function clear(guildId, actorId) { windows.delete(String(guildId) + ":" + String(actorId)); }
  return { record, clear };
}
