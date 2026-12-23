import express from "express";
import { createServer } from "node:http";
import { createHmac } from "node:crypto";
import path from "node:path";
import { clerkMiddleware, clerkClient, getAuth } from "@clerk/express";
import { publishableKeyFromHost } from "@clerk/shared/keys";
import { createProxyMiddleware } from "http-proxy-middleware";
import { CLERK_PROXY_PATH, clerkProxyMiddleware, getClerkProxyHost } from "./clerkProxyMiddleware";

const app=express();
app.use(CLERK_PROXY_PATH,clerkProxyMiddleware());
// Framework JS/CSS/fonts contain no account data. Lazy imports must not depend on
// session refreshes or fan out into two Clerk API requests per component chunk.
// Keep HTML, components, media, uploads, account APIs and WebSockets owner-gated.
if(!process.env.STREAMLIT_STATIC_DIR) throw new Error("Framework asset directory not configured");
app.use("/terminal/static",express.static(process.env.STREAMLIT_STATIC_DIR,{
  index:false,redirect:false,dotfiles:"deny",fallthrough:false,
  immutable:true,maxAge:"1y",
}));
app.use("/terminal/static",(err:any,_req:any,res:any,_next:any)=>{
  res.status(err.status===404?404:400).type("text/plain").send("Asset unavailable");
});
app.use(clerkMiddleware(req=>({
  publishableKey:publishableKeyFromHost(getClerkProxyHost(req)??"",process.env.CLERK_PUBLISHABLE_KEY),
})));
app.use((_req,res,next)=>{res.setHeader("Cache-Control","no-store");next();});
const ownerEmail=process.env.OWNER_EMAIL?.trim().toLowerCase();
const secret=process.env.SESSION_SECRET;
async function owner(userId:string,sessionId:string) {
  if(!ownerEmail || !secret) throw new Error("Owner not configured");
  const [u,s]=await Promise.all([clerkClient.users.getUser(userId),clerkClient.sessions.getSession(sessionId)]);
  return !u.banned && !u.locked && s.status==="active" && s.userId===userId &&
    u.emailAddresses.some(e=>e.id===u.primaryEmailAddressId && e.verification?.status==="verified" && e.emailAddress.toLowerCase()===ownerEmail);
}
function inject(req:any,userId:string,sessionId:string){
  for(const key of Object.keys(req.headers)) if(key.startsWith("x-ajs-")) delete req.headers[key];
  req.headers["x-ajs-owner"]=userId;
  req.headers["x-ajs-session"]=sessionId;
  req.headers["x-ajs-proof"]=createHmac("sha256",secret!).update(`${userId}:${sessionId}`).digest("hex");
}
async function gate(req:any,res:any,next:any){
  try{
    const {userId,sessionId}=getAuth(req);
    if(!userId||!sessionId) return res.status(401).json({authorized:false});
    if(!await owner(userId,sessionId)) return res.status(403).json({authorized:false});
    inject(req,userId,sessionId);next();
  }catch{res.status(503).json({authorized:false});}
}
app.get("/auth/owner",gate,(_req,res)=>res.json({authorized:true}));
const proxy=createProxyMiddleware({
  target:"http://127.0.0.1:18501",changeOrigin:false,ws:false,
  on:{error:(_err,_req,res:any)=>{if(res.writeHead)res.writeHead(503).end("Terminal temporarily unavailable");}},
});
// Do not mount on /terminal (Express would remove the prefix Streamlit needs).
app.use((req,res,next)=>{
  if(req.path==="/terminal" || req.path.startsWith("/terminal/")) return gate(req,res,()=>proxy(req,res,next));
  next();
});
app.get("/healthz",(_req,res)=>res.json({service:"owner-gateway"}));
app.use(express.static(path.resolve("dist/public"),{index:false}));
app.use((req,res)=>{if(req.method==="GET")res.sendFile(path.resolve("dist/public/index.html"));else res.sendStatus(404);});
const server=createServer(app);
server.on("upgrade",async(req,socket,head)=>{
  try{
    const host=getClerkProxyHost(req);
    if(!req.url?.startsWith("/terminal/")|| !host || req.headers.origin!==`https://${host}`) throw new Error("Origin");
    const headers=new Headers();
    for(const [key,value] of Object.entries(req.headers)) if(value) headers.set(key,Array.isArray(value)?value.join(","):value);
    const state=await clerkClient.authenticateRequest(new Request(`https://${host}${req.url}`,{headers}),{
      publishableKey:publishableKeyFromHost(host,process.env.CLERK_PUBLISHABLE_KEY),
      authorizedParties:[`https://${host}`],
    });
    const auth=state.toAuth();
    if(!auth?.userId||!auth.sessionId||!await owner(auth.userId,auth.sessionId)) throw new Error("Denied");
    inject(req,auth.userId,auth.sessionId);
    proxy.upgrade!(req,socket,head);
    const timer=setInterval(async()=>{try{if(!await owner(auth.userId!,auth.sessionId!))socket.destroy();}catch{socket.destroy();}},30000);
    socket.on("close",()=>clearInterval(timer));
  }catch{socket.end("HTTP/1.1 401 Unauthorized\r\nConnection: close\r\n\r\n");}
});
server.listen(Number(process.env.PORT||18109),"0.0.0.0",()=>console.log("Owner-only paper gateway ready"));
