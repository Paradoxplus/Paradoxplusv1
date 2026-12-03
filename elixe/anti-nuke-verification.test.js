import test from "node:test";
import assert from "node:assert/strict";
import { createDestructiveSignalTracker, findVerifiedAuditEntry, countVerifiedAuditActions } from "./anti-nuke-verification.js";

function makeGuild(reads) {
  let index = 0;
  return { fetchAuditLogs: async () => {
    const value = reads[Math.min(index, reads.length - 1)];
    index++;
    if (value instanceof Error) throw value;
    return { entries: new Map(value.map(entry => [entry.id, entry])) };
  }};
}
const entry = (overrides = {}) => ({
  id: "audit-1", targetId: "target-1", executorId: "actor-1", createdTimestamp: Date.now(), ...overrides
});

test("audit lookup requires the same entry and executor twice", async () => {
  const candidate = entry();
  const result = await findVerifiedAuditEntry(makeGuild([[candidate], [{ ...candidate }]]),
    12, item => item.targetId === "target-1", 5000,
    { attempts: 1, retryDelayMs: 0, confirmDelayMs: 0 });
  assert.equal(result.id, "audit-1");
  assert.equal(result.executorId, "actor-1");
});

test("audit lookup rejects a changed executor on the second read", async () => {
  const candidate = entry();
  const result = await findVerifiedAuditEntry(makeGuild([[candidate], [{ ...candidate, executorId: "actor-2" }]]),
    12, item => item.targetId === "target-1", 5000,
    { attempts: 1, retryDelayMs: 0, confirmDelayMs: 0 });
  assert.equal(result, null);
});

test("audit lookup rejects a different target or missing confirmation", async () => {
  const candidate = entry();
  const result = await findVerifiedAuditEntry(makeGuild([[candidate], [entry({ id: "audit-2", targetId: "other" })]]),
    12, item => item.targetId === "target-1", 5000,
    { attempts: 1, retryDelayMs: 0, confirmDelayMs: 0 });
  assert.equal(result, null);
});

test("tracker requires three repeated actions or two destructive categories", () => {
  const tracker = createDestructiveSignalTracker({ windowMs: 12000 });
  assert.equal(tracker.record("guild", "actor", "channel-delete", 1000).triggered, false);
  assert.equal(tracker.record("guild", "actor", "channel-delete", 2000).triggered, false);
  assert.equal(tracker.record("guild", "actor", "channel-delete", 3000).triggered, true);
  assert.equal(tracker.record("guild", "actor-2", "channel-delete", 1000).triggered, false);
  const mixed = tracker.record("guild", "actor-2", "role-delete", 2000);
  assert.equal(mixed.triggered, true);
  assert.deepEqual(mixed.categories.sort(), ["channels", "roles"]);
});

test("tracker expires old evidence and separates actors", () => {
  const tracker = createDestructiveSignalTracker({ windowMs: 12000 });
  tracker.record("guild", "actor", "channel-delete", 1000);
  assert.equal(tracker.record("guild", "other", "role-delete", 1100).triggered, false);
  const fresh = tracker.record("guild", "actor", "role-delete", 14000);
  assert.equal(fresh.triggered, false);
  assert.equal(fresh.count, 1);
});

test("mass-action threshold requires the same audit entries in both reads", async () => {
  const items = [entry({ id: "a" }), entry({ id: "b" }), entry({ id: "c" })];
  const stableGuild = makeGuild([items, items.map(item => ({ ...item }))]);
  const stable = await countVerifiedAuditActions(stableGuild, 22, "actor-1", 5000, 3, { confirmDelayMs: 0 });
  assert.equal(stable.confirmed, true);
  assert.equal(stable.count, 3);

  const changingGuild = makeGuild([items, [items[0], items[1], entry({ id: "d" })]]);
  const changing = await countVerifiedAuditActions(changingGuild, 22, "actor-1", 5000, 3, { confirmDelayMs: 0 });
  assert.equal(changing.confirmed, false);
  assert.equal(changing.count, 2);
});
