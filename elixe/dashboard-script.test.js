import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {Script} from "node:vm";

const html=readFileSync(new URL("../dashboard/app.html",import.meta.url),"utf8");
test("customer dashboard inline script parses as valid JavaScript",()=>{
 const scripts=[...html.matchAll(/<script>([\\s\\S]*?)<\\/script>/g)];
 assert.equal(scripts.length,1,"Expected exactly one inline dashboard script");
 assert.doesNotThrow(()=>new Script(scripts[0][1]),"Dashboard script must parse before it is served");
});
test("dashboard JavaScript references elements present in its HTML",()=>{
 const script=[...html.matchAll(/<script>([\\s\\S]*?)<\\/script>/g)][0]?.[1]||"";
 const ids=new Set([...html.matchAll(/\\bid="([^"]+)"/g)].map(match=>match[1]));
 const refs=[...script.matchAll(/\\$\\("([^"]+)"\\)/g)].map(match=>match[1]);
 const missing=[...new Set(refs.filter(id=>!ids.has(id)))];
 assert.deepEqual(missing,[],"Every literal dashboard element lookup must exist in the page");
});
