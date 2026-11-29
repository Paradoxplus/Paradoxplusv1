import test from "node:test";
import assert from "node:assert/strict";
import {getPerformanceSnapshot,recordDecisionLatency} from "./performance.js";

test("FastResponse metrics report percentiles and 50ms target coverage",()=>{
 recordDecisionLatency(10);
 recordDecisionLatency(40);
 recordDecisionLatency(60);
 const result=getPerformanceSnapshot();
 assert.ok(result.sampleCount>=3);
 assert.equal(result.within50MsPercent,Number(((result.sampleCount-1)/result.sampleCount*100).toFixed(2)));
 assert.ok(result.p50Ms!==null);
 assert.ok(result.p95Ms!==null);
});
