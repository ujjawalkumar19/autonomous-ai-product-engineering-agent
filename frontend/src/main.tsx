import { Operational } from './Operational';
import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import { InvestigationPanel } from './Investigation';
import { ProductWorkspace } from './ProductWorkspace';
import { Ownership } from './Ownership';
import { Notifications } from './Notifications';
import { Knowledge } from './Knowledge';
import { Workflow } from './Workflow';

type Conversation = {id: string; issue_id: string};
type Detail = Conversation & {status: string; messages: {id:string; role:string; content:string}[]};
function App() {
  const [token,setToken] = useState(sessionStorage.getItem('token') || '');
  const [org,setOrg] = useState(''); const [email,setEmail] = useState(''); const [password,setPassword] = useState('');
  const [items,setItems] = useState<Conversation[]>([]); const [detail,setDetail] = useState<Detail | null>(null);
  const [text,setText] = useState(''); const [error,setError] = useState(''); const [busy,setBusy] = useState(false);
  async function request(path:string, init:RequestInit = {}) {
    const res = await fetch('/api'+path, {...init, headers: {'Content-Type':'application/json', ...(token ? {Authorization:`Bearer ${token}`} : {}), ...init.headers}});
    if (!res.ok) { const body = await res.json().catch(()=>null); const detail = typeof body?.detail === 'string' ? `: ${body.detail}` : ''; throw new Error(`Request failed (${res.status})${detail}`); }
    return res.json();
  }
  async function refresh() { setItems(await request('/conversations')); }
  useEffect(() => { if(token) refresh().catch(e => setError(e.message)); }, [token]);
  async function open(id:string) { setDetail(await request('/conversations/'+id)); }
  async function send() { if(!text.trim()) return; setBusy(true); setError(''); try { if(detail) { await request('/conversations/'+detail.id+'/messages',{method:'POST',body:JSON.stringify({content:text})}); await open(detail.id); } else { const c = await request('/conversations',{method:'POST',body:JSON.stringify({content:text})}); await refresh(); await open(c.id); } setText(''); } catch(e) {setError((e as Error).message);} finally {setBusy(false);} }
  if(!token) return <main className="mx-auto mt-20 max-w-sm rounded-xl bg-white p-8 shadow"><h1 className="mb-6 text-2xl font-semibold">Sign in</h1><form className="grid gap-3" onSubmit={async e=>{e.preventDefault(); try { const result=await request('/auth/login',{method:'POST',body:JSON.stringify({organisation_id:org,email,password})}); sessionStorage.setItem('token',result.access_token); setToken(result.access_token); } catch(err) {setError((err as Error).message);} }}><input aria-label="Organisation ID" placeholder="Organisation ID" value={org} onChange={e=>setOrg(e.target.value)} required/><input aria-label="Email" placeholder="Email" value={email} onChange={e=>setEmail(e.target.value)} required/><input aria-label="Password" type="password" placeholder="Password" value={password} onChange={e=>setPassword(e.target.value)} required/><button>Sign in</button>{error && <p role="alert">{error}</p>}</form></main>;
  return <main className="mx-auto flex min-h-screen max-w-6xl flex-col gap-4 p-5 md:flex-row"><aside className="w-full rounded-xl bg-white p-5 md:w-64"><h1 className="mb-4 font-bold">Requirements</h1><button onClick={()=>setDetail(null)}>New request</button><div className="mt-6 grid gap-2">{items.map(c=><button className="truncate bg-slate-100 text-left text-slate-800" key={c.id} onClick={()=>open(c.id).catch(e=>setError(e.message))}>Request {c.issue_id.slice(0,8)}</button>)}</div><Notifications request={request}/><button className="mt-8 bg-slate-700" onClick={()=>{sessionStorage.removeItem('token');setToken('');setDetail(null);}}>Sign out</button></aside><section className="flex min-h-[80vh] flex-1 flex-col rounded-xl bg-white p-6"><h2 className="text-xl font-semibold">{detail ? 'Conversation' : 'Describe your request'}</h2><p className="mt-2 text-sm text-slate-500">{detail ? `Status: ${detail.status}` : 'Start with the problem and its impact.'}</p><div className="flex-1 space-y-3 py-6">{detail?.messages.map(m=><div key={m.id} className="rounded-lg bg-slate-100 p-4"><span className="text-xs font-bold uppercase">{m.role}</span><p className="whitespace-pre-wrap">{m.content}</p></div>)}</div>{error && <p role="alert" className="mb-2 text-red-700">{error}</p>}<textarea aria-label="Message" rows={3} value={text} onChange={e=>setText(e.target.value)} placeholder="What would you like to report?"/><button className="mt-3 self-end" disabled={busy || !text.trim()} onClick={send}>{busy ? 'Saving…' : 'Send'}</button>{detail && <><Workflow conversationId={detail.id} issueId={detail.issue_id} request={request} onComplete={()=>open(detail.id)}/><Knowledge request={request}/><Ownership issueId={detail.issue_id} request={request}/><Operational issueId={detail.issue_id} request={request}/><ProductWorkspace issueId={detail.issue_id} request={request}/><InvestigationPanel issueId={detail.issue_id} request={request}/></>}</section></main>;
}
createRoot(document.getElementById('root')!).render(<App/>);
