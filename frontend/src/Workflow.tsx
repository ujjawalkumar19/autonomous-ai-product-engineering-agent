import {useEffect, useState} from 'react';
type Request=(path:string,init?:RequestInit)=>Promise<any>;
type Run={id:string;status:string;outcome:{decision?:string;error?:string;reason?:string;gaps?:{key:string;status:string}[]};created_at:string};
export function Workflow({conversationId,issueId,request,onComplete}:{conversationId:string;issueId:string;request:Request;onComplete:()=>Promise<void>}) {
  const [runs,setRuns]=useState<Run[]>([]);const [busy,setBusy]=useState(false);const [error,setError]=useState('');
  async function load(){setRuns(await request(`/issues/${issueId}/workflow-runs`));}
  useEffect(()=>{setError('');load().catch(e=>setError(e.message));},[issueId]);
  async function start(){setBusy(true);setError('');try{await request(`/conversations/${conversationId}/workflow-runs`,{method:'POST'});await load();await onComplete();}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
  return <section className="mt-4 rounded bg-slate-50 p-4"><h3 className="font-semibold">Requirement gathering</h3><p className="text-sm text-slate-600">Runs use the configured AI provider; decisions are suggestions and do not start another workflow automatically.</p><button className="mt-2" onClick={start} disabled={busy}>{busy?'Analysing…':'Analyse conversation'}</button>{error && <p role="alert" className="text-red-700">{error}</p>}{runs.map(r=><div className="mt-2 border-t pt-2 text-sm" key={r.id}><p>{r.status} · {r.outcome.decision || r.outcome.error || r.outcome.reason || 'In progress'}</p>{r.outcome.gaps?.map(g=><span className="mr-2" key={g.key}>{g.key}: {g.status}</span>)}</div>)}</section>;
}
