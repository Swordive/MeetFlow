// Authenticated API client. Vite proxies /api to FastAPI during development.
const BASE = import.meta.env.VITE_API_URL || "/api/v1";
export const API_BASE = BASE;
const STORE_KEY = "homingo.tokens";
export const tokens = {
  get() { try { return JSON.parse(localStorage.getItem(STORE_KEY)) || null; } catch { return null; } },
  set(t) { localStorage.setItem(STORE_KEY, JSON.stringify(t)); },
  clear() { localStorage.removeItem(STORE_KEY); },
};
export class ApiError extends Error { constructor(status, message) { super(message); this.status = status; } }
function messageFrom(data, fallback) { const d=data?.detail; if(typeof d==="string") return d; if(Array.isArray(d)&&d.length) return d.map(e=>e.msg).join(". "); return fallback; }
let refreshing=null;
async function refreshTokens(){const current=tokens.get();if(!current?.refresh_token)return false;refreshing??=fetch(`${BASE}/auth/refresh`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({refresh_token:current.refresh_token})}).then(async r=>{if(!r.ok){tokens.clear();return false;}tokens.set(await r.json());return true;}).catch(()=>false).finally(()=>{refreshing=null;});return refreshing;}
export async function api(path,{method="GET",body,params,auth=true}={}){
 const query=params?"?"+new URLSearchParams(Object.entries(params).filter(([,v])=>v!==undefined&&v!==null&&v!=="")).toString():"";
 const send=()=>{const headers={};if(body!==undefined && !(body instanceof FormData))headers["Content-Type"]="application/json";const t=tokens.get();if(auth&&t?.access_token)headers.Authorization=`Bearer ${t.access_token}`;return fetch(`${BASE}${path}${query}`,{method,headers,body:body===undefined?undefined:body instanceof FormData?body:JSON.stringify(body)});};
 let res;try{res=await send();}catch{throw new ApiError(0,"Can't reach the server. Check that the backend is running.");}
 if(res.status===401&&auth&&(await refreshTokens()))res=await send();
 if(res.status===204)return null;const data=await res.json().catch(()=>null);if(!res.ok)throw new ApiError(res.status,messageFrom(data,`Request failed (${res.status}).`));return data;
}

// Download a file that needs the login token (a plain link cannot send it).
export async function downloadFile(path, filename) {
  const t = tokens.get();
  const res = await fetch(`${BASE}${path}`, { headers: t?.access_token ? { Authorization: `Bearer ${t.access_token}` } : {} });
  if (!res.ok) { const d = await res.json().catch(() => null); throw new ApiError(res.status, messageFrom(d, "Download failed.")); }
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url; a.download = filename; a.click();
  URL.revokeObjectURL(url);
}
