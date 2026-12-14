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

type Conversation = {id:string;issue_id:string};
type Detail = Conversation & {status:string;messages:{id:string;role:string;content:string}[]};

function App() {
  const [token,setToken] = useState(sessionStorage.getItem('token') || '');
  const [checkingDemo,setCheckingDemo] = useState(!sessionStorage.getItem('token'));
  const [demo,setDemo] = useState(false);
  const [org,setOrg] = useState(''); const [email,setEmail] = useState(''); const [password,setPassword] = useState('');
  const [items,setItems] = useState<Conversation[]>([]); const [detail,setDetail] = useState<Detail | null>(null);
  const [text,setText] = useState(''); const [error,setError] = useState(''); const [busy,setBusy] = useState(false);

  useEffect(() => {
    if (token) return;
    let cancelled = false;
    fetch('/api/auth/demo', {method:'POST'}).then(async response => {
      if (!response.ok) return;
      const result = await response.json();
      if (!cancelled) { sessionStorage.setItem('token',result.access_token); setDemo(true); setToken(result.access_token); }
    }).catch(() => {}).finally(() => { if (!cancelled) setCheckingDemo(false); });
    return () => { cancelled = true; };
  }, [token]);

  async function request(path:string, init:RequestInit = {}) {
    const res = await fetch('/api'+path, {...init, headers: {'Content-Type':'application/json', ...(token ? {Authorization:`Bearer ${token}`} : {}), ...init.headers}});
    if (!res.ok) { const body = await res.json().catch(()=>null); const detail = typeof body?.detail === 'string' ? `: ${body.detail}` : ''; throw new Error(`Request failed (${res.status})${detail}`); }
    return res.json();
  }
  async function refresh() { setItems(await request('/conversations')); }
  useEffect(() => { if(token) refresh().catch(e => setError(e.message)); }, [token]);
  async function open(id:string) { setDetail(await request('/conversations/'+id)); }
  async function send() {
    if (!text.trim() || busy) return;
    setBusy(true); setError('');
    try {
      let id = detail?.id;
      if (id) await request(`/conversations/${id}/messages`, {method:'POST',body:JSON.stringify({content:text})});
      else { const created = await request('/conversations', {method:'POST',body:JSON.stringify({content:text})}); id = created.id; }
      if (!id) throw new Error('Could not open the conversation');
      setText(''); await refresh(); await open(id);
      const result = await request(`/conversations/${id}/workflow-runs`, {method:'POST'});
      await open(id);
      if (result.status !== 'completed') setError('Your message was saved, but AI analysis could not finish. Check the AI status in Advanced workspace and try Analyse conversation again.');
    } catch(e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  if (!token && checkingDemo) return <main className="mx-auto mt-20 max-w-sm rounded-xl bg-white p-8">Opening local demo…</main>;
  if (!token) return <main className="mx-auto mt-20 max-w-sm rounded-xl bg-white p-8 shadow"><h1 className="mb-6 text-2xl font-semibold">Sign in</h1><form className="grid gap-3" onSubmit={async e=>{e.preventDefault(); try { const result=await request('/auth/login',{method:'POST',body:JSON.stringify({organisation_id:org,email,password})}); sessionStorage.setItem('token',result.access_token);setToken(result.access_token); } catch(err) {setError((err as Error).message);} }}><input aria-label="Organisation ID" placeholder="Organisation ID" value={org} onChange={e=>setOrg(e.target.value)} required/><input aria-label="Email" placeholder="Email" value={email} onChange={e=>setEmail(e.target.value)} required/><input aria-label="Password" placeholder="Password" type="password" value={password} onChange={e=>setPassword(e.target.value)} required/><button>Sign in</button>{error && <p role="alert">{error}</p>}</form></main>;
  return <main className="mx-auto flex min-h-screen max-w-6xl flex-col gap-4 p-5 md:flex-row">
    <aside className="w-full rounded-xl bg-white p-5 md:w-64"><h1 className="mb-4 font-bold">AI Agent</h1><button onClick={()=>{setDetail(null);setError('');}}>New chat</button><div className="mt-6 grid gap-2">{items.map(c=><button className="truncate bg-slate-100 text-left text-slate-800" key={c.id} onClick={()=>open(c.id).catch(e=>setError(e.message))}>Chat {c.issue_id.slice(0,8)}</button>)}</div><Notifications request={request}/>{!demo && <button className="mt-8 bg-slate-700" onClick={()=>{sessionStorage.removeItem('token');setToken('');setDetail(null);}}>Sign out</button>}</aside>
    <section className="flex min-h-[80vh] flex-1 flex-col rounded-xl bg-white p-6"><h2 className="text-xl font-semibold">{detail ? 'Conversation' : 'How can I help?'}</h2><p className="mt-2 text-sm text-slate-500">Describe a problem or feature. The agent will respond after you send it.</p><div className="flex-1 space-y-3 py-6" aria-live="polite">{detail?.messages.map(m=><div key={m.id} className="rounded-lg bg-slate-100 p-4"><span className="text-xs font-bold uppercase">{m.role === 'assistant' ? 'AI agent' : 'You'}</span><p className="whitespace-pre-wrap">{m.content}</p></div>)}{busy && <p className="text-sm text-slate-500">AI is thinking…</p>}</div>{error && <p role="alert" className="mb-2 text-red-700">{error}</p>}<textarea aria-label="Message" rows={3} value={text} onChange={e=>setText(e.target.value)} placeholder="Describe your problem or idea…"/><button className="mt-3 self-end" disabled={busy || !text.trim()} onClick={send}>{busy ? 'Thinking…' : 'Send'}</button>{detail && <details className="mt-5 border-t border-slate-200 pt-4"><summary className="cursor-pointer font-medium">Advanced workspace</summary><Workflow conversationId={detail.id} issueId={detail.issue_id} request={request} onComplete={()=>open(detail.id)}/><Knowledge request={request}/><Ownership issueId={detail.issue_id} request={request}/><Operational issueId={detail.issue_id} request={request}/><ProductWorkspace issueId={detail.issue_id} request={request}/><InvestigationPanel issueId={detail.issue_id} request={request}/></details>}</section>
  </main>;
}
createRoot(document.getElementById('root')!).render(<App/>);
