import {useEffect, useState} from 'react';
type Request=(path:string,init?:RequestInit)=>Promise<any>;
type Run={id:string;outcome:{classification?:{possible_duplicate_ids:string[]}}};
type Link={id:string;original_issue_id:string;evidence:string};
export function DuplicateLinks({issueId,runs,request}:{issueId:string;runs:Run[];request:Request}) {
  const [links,setLinks]=useState<Link[]>([]);const [evidence,setEvidence]=useState('');const [error,setError]=useState('');const [busy,setBusy]=useState(false);
  async function load(){setLinks(await request(`/issues/${issueId}/duplicates`));}
  useEffect(()=>{setLinks([]);load().catch(e=>setError(e.message));},[issueId]);
  async function confirm(runId:string,original:string){setBusy(true);setError('');try{await request(`/issues/${issueId}/duplicates`,{method:'POST',body:JSON.stringify({original_issue_id:original,workflow_run_id:runId,evidence})});setEvidence('');await load();}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
  return <div className="mt-3 border-t pt-2"><h4 className="font-semibold">Duplicate review</h4><p className="text-sm">Candidates are unverified. Staff must compare component, symptoms, scope and evidence before confirming.</p><input className="my-2 w-full" aria-label="Duplicate evidence" value={evidence} onChange={e=>setEvidence(e.target.value)} placeholder="Evidence for a confirmed match"/>{runs.flatMap(run=>(run.outcome.classification?.possible_duplicate_ids||[]).map(id=><div key={`${run.id}-${id}`} className="my-1 text-sm">Candidate {id} <button disabled={busy || evidence.trim().length<10} onClick={()=>confirm(run.id,id)}>Confirm match</button></div>))}{links.map(link=><p className="text-sm" key={link.id}>Confirmed: {link.original_issue_id} · {link.evidence}</p>)}{error && <p role="alert" className="text-red-700">{error}</p>}</div>;
}
