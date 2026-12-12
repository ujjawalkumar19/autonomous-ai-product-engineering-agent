import { useEffect, useState } from 'react';

type Investigation = {id:string; status:string; events:{type:string; details:Record<string, unknown>; created_at:string}[]; approvals:{id:string; action:string; status:string; artifact_sha256:string; comment:string | null}[]};
type Request = (path:string, init?:RequestInit) => Promise<any>;

export function InvestigationPanel({issueId, request}: {issueId:string; request:Request}) {
  const [items,setItems] = useState<{id:string;status:string}[]>([]);
  const [selected,setSelected] = useState<Investigation | null>(null);
  const [error,setError] = useState(''); const [busy,setBusy] = useState(false); const [comment,setComment] = useState('');
  async function reload() { const list = await request(`/issues/${issueId}/investigations`); setItems(list); return list; }
  async function open(id:string) { setSelected(await request(`/investigations/${id}`)); }
  useEffect(() => { setSelected(null); reload().catch(e=>setError(e.message)); }, [issueId]);
  async function act(fn:()=>Promise<void>) { setBusy(true);setError('');try {await fn();} catch(e) {setError((e as Error).message);} finally {setBusy(false);} }
  return <section className="mt-5 border-t border-slate-200 pt-5"><h3 className="font-semibold">Bug investigation</h3><p className="my-2 text-sm text-slate-600">The collection fixture is a test target; it does not represent a production system. Sandbox execution requires a separately configured Docker runtime.</p>
    <button disabled={busy} onClick={()=>act(async()=>{const created=await request(`/issues/${issueId}/investigations`,{method:'POST'});await reload();await open(created.id);})}>Create investigation</button> <button className="bg-slate-700" disabled={busy} onClick={()=>act(async()=>{await reload();})}>Refresh investigations</button>
    <div className="my-3 flex flex-wrap gap-2">{items.map(i=><button key={i.id} className="bg-slate-100 text-slate-800" onClick={()=>act(()=>open(i.id))}>{i.id.slice(0,8)} · {i.status}</button>)}</div>
    {selected && <div><p className="font-medium">Status: {selected.status}</p>{['awaiting_investigation','sandbox_unavailable'].includes(selected.status) && <button className="mt-2" disabled={busy} onClick={()=>act(async()=>{await request(`/investigations/${selected.id}/fixture-reproduction`,{method:'POST'});await open(selected.id);await reload();})}>Run collection fixture test</button>}<h4 className="mt-3 font-semibold">Activity</h4><ol className="space-y-2">{selected.events.map((event,index)=><li key={index} className="rounded bg-slate-50 p-2 text-sm"><div>{event.type} · {new Date(event.created_at).toLocaleString()}</div><pre className="overflow-auto whitespace-pre-wrap">{JSON.stringify(event.details,null,2)}</pre></li>)}</ol>
      <h4 className="mt-3 font-semibold">Approvals</h4>{selected.approvals.length === 0 && <p className="text-sm text-slate-600">No approval requests.</p>}{selected.approvals.map(a=><div className="my-2 rounded bg-slate-50 p-3" key={a.id}><p>{a.action} · {a.status}</p><p className="break-all text-xs">Artifact SHA-256: {a.artifact_sha256}</p>{a.comment && <p>{a.comment}</p>}{a.status==='pending' && <div className="mt-2 flex flex-wrap gap-2"><input aria-label="Review comment" value={comment} onChange={e=>setComment(e.target.value)} placeholder="Review comment"/>{(['approved','rejected'] as const).map(decision=><button key={decision} disabled={busy} onClick={()=>act(async()=>{await request(`/investigations/${selected.id}/approvals/${a.id}/decision`,{method:'POST',body:JSON.stringify({decision,comment})});setComment('');await open(selected.id);})}>{decision === 'approved' ? 'Approve' : 'Reject'}</button>)}</div>}</div>)}</div>}
    {error && <p role="alert" className="mt-2 text-red-700">{error}</p>}</section>;
}
