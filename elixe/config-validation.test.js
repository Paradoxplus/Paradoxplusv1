import test from "node:test";
import assert from "node:assert/strict";
import {validateCustomerConfig} from "./config-validation.js";
const guild={id:"123456789012345678",channels:{cache:new Map(),fetch:async()=>null},members:{me:{id:"bot"},fetchMe:async()=>({id:"bot"})}};
test("accepts valid per-guild module and threshold settings",async()=>{
 const result=await validateCustomerConfig({modules:{antiNuke:false,joinProtection:true},thresholds:{actions:5,seconds:20}}, {modules:{auditMonitoring:true},thresholds:{joins:8,joinSeconds:15},trustedUserIds:[],logChannelId:null},guild);
 assert.equal(result.modules.antiNuke,false);assert.equal(result.modules.auditMonitoring,true);assert.equal(result.thresholds.actions,5);assert.equal(result.thresholds.joins,8);
});
test("rejects unknown fields and invalid threshold values",async()=>{
 await assert.rejects(()=>validateCustomerConfig({owner:true},{modules:{},thresholds:{}},guild),/Unsupported configuration field/);
 await assert.rejects(()=>validateCustomerConfig({thresholds:{actions:99}},{modules:{},thresholds:{}},guild),/whole number/);
});
test("rejects malformed or excessive trusted-user lists",async()=>{
 await assert.rejects(()=>validateCustomerConfig({trustedUserIds:["not-a-snowflake"]},{modules:{},thresholds:{}},guild),/valid Discord user IDs/);
});
test("only accepts alert channels in the selected guild with required bot permissions",async()=>{
 const channel={id:"223456789012345678",guildId:guild.id,isTextBased:()=>true,isThread:()=>false,permissionsFor:()=>({has:()=>true})};
 guild.channels.cache.set(channel.id,channel);
 const result=await validateCustomerConfig({logChannelId:channel.id},{modules:{},thresholds:{}},guild);
 assert.equal(result.logChannelId,channel.id);
 await assert.rejects(()=>validateCustomerConfig({logChannelId:"323456789012345678"},{modules:{},thresholds:{}},guild),/text channel/);
});
