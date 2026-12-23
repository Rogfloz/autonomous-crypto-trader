import assert from "node:assert/strict";
import { checkOwnerAccess } from "./src/access-check";
async function run() {
  for (const [status, expected] of [[401,"unauth"],[403,"denied"]] as const) {
    let calls=0;
    assert.equal(await checkOwnerAccess("/",async()=>{calls++;return new Response("",{status});},0),expected);
    assert.equal(calls,1);
  }
  let calls=0;
  assert.equal(await checkOwnerAccess("/",async()=>{
    calls++;
    if(calls===1) throw new TypeError("Network offline");
    if(calls===2) return new Response("",{status:502});
    return Response.json({authorized:true});
  },0),"ok");
  assert.equal(calls,3);
  assert.equal(await checkOwnerAccess("/",async()=>Response.json({authorized:false}),0),"denied");
  assert.equal(await checkOwnerAccess("/",async()=>new Response("",{status:503}),0),"setup");
  assert.equal(await checkOwnerAccess("/",async()=>{throw new Error("Offline");},0),"error");
  console.log("PASS: network recovery, bounded failures, and immediate authorization denials");
}
run();
