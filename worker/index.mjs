// R3 candidate: static RSS URL mapping only. No credentials or dynamic writes.
// Unknown: actual workerd/Cloudflare routing and native Assets headers; local mock only.
// Risks: invalid path or upstream response; no arbitrary origin fetch.
const PREFIX='/ghactions-rss';
export async function describeFeed(url){
  if(!url.pathname.startsWith(PREFIX+'/'))throw Error('NOT_FOUND');
  const path=url.pathname.slice(PREFIX.length),route=path+url.search;
  if(route.length>4096||path.startsWith('//')||/[\\\u0000-\u0020\u007f]/.test(route))throw Error('INVALID_ROUTE');
  for(const segment of path.split('/')){const d=decodeURIComponent(segment);if(d==='.'||d==='..'||/[\u0000-\u001f\u007f]/.test(d))throw Error('INVALID_ROUTE');}
  const formats=url.searchParams.getAll('format');if(formats.length>1||(formats.length===1&&!['rss','atom'].includes(formats[0])))throw Error('INVALID_FORMAT');
  const id=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode('v1\n'+route))),b=>b.toString(16).padStart(2,'0')).join('');
  return {id,output:formats[0]||'rss'};
}
const fail=(request,status,message,headers={})=>new Response(request.method==='HEAD'?null:message,{status,headers:{'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',...headers}});
export async function handleRequest(request,env){
  if(!['GET','HEAD'].includes(request.method))return fail(request,405,'Method not allowed',{Allow:'GET, HEAD'});
  const url=new URL(request.url);
  if(url.pathname==='/reader')return new Response(null,{status:308,headers:{Location:'/reader/'+url.search}});
  if(!url.pathname.startsWith(PREFIX+'/'))return fail(request,404,'Not found');
  let feed;try{feed=await describeFeed(url);}catch{return fail(request,400,'Invalid route');}
  try{
    const target=new URL(`/reader/feeds/${feed.output}/${feed.id}.xml`,url.origin),headers=new Headers();
    for(const k of ['If-None-Match','If-Modified-Since'])if(request.headers.has(k))headers.set(k,request.headers.get(k));
    const response=await env.ASSETS.fetch(new Request(target,{method:request.method,headers,redirect:'manual'}));
    if(response.status===404)return fail(request,404,'Not found');
    if(![200,304].includes(response.status))return fail(request,502,'Distribution unavailable');
    if(response.status===200&&!/^(application\/(rss\+xml|atom\+xml|xml)|text\/xml)(;|$)/i.test(response.headers.get('Content-Type')||''))return fail(request,502,'Invalid distribution');
    const h=new Headers(response.headers);h.set('Content-Type',`application/${feed.output}+xml; charset=utf-8`);h.set('X-Content-Type-Options','nosniff');h.set('Cache-Control','public, max-age=0, must-revalidate');
    return new Response(request.method==='HEAD'||response.status===304?null:response.body,{status:response.status,headers:h});
  }catch{return fail(request,502,'Distribution unavailable');}
}
export default {fetch:handleRequest};
