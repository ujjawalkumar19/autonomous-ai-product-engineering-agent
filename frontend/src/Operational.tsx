import { useEffect, useState } from 'react';

type Request = (path: string, options?: RequestInit) => Promise<any>;
type Comparison = { id: string; outcome: string; explanation: string; evidence_status: string; observation_reference: string; created_at: string };

export function Operational({ issueId, request }: { issueId: string; request: Request }) {
  const [items, setItems] = useState<Comparison[]>([]);
  const [policy, setPolicy] = useState('');
  const [configuration, setConfiguration] = useState('');
  const [observed, setObserved] = useState('');
  const [reference, setReference] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const path = `/issues/${issueId}/operational-comparisons`;
  async function load() { setItems(await request(path)); }
  useEffect(() => { setItems([]); setError(''); }, [issueId]);
  async function submit() {
    setBusy(true); setError('');
    try {
      await request(path, { method: 'POST', body: JSON.stringify({policy_document_id: policy, configuration_document_id: configuration, observed_cutoff: observed, observation_reference: reference}) });
      await load();
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  return <section className="mt-5 border-t border-slate-200 pt-5"><h3 className="font-semibold">Operational evidence comparison</h3>
    <p className="my-2 text-sm text-slate-600">Staff can compare approved knowledge records. Observed behaviour is staff-attested and must be independently verified.</p>
    <div className="grid gap-2"><input aria-label="Policy document ID" placeholder="Approved policy document ID" value={policy} onChange={e=>setPolicy(e.target.value)}/><input aria-label="Configuration document ID" placeholder="Approved configuration document ID" value={configuration} onChange={e=>setConfiguration(e.target.value)}/><label>Observed cutoff <input aria-label="Observed cutoff" type="time" value={observed} onChange={e=>setObserved(e.target.value)}/></label><input aria-label="Observation reference" placeholder="Observation evidence reference" value={reference} onChange={e=>setReference(e.target.value)}/></div>
    <div className="mt-2 flex gap-2"><button disabled={busy || !policy.trim() || !configuration.trim() || !observed || !reference.trim()} onClick={submit}>Compare evidence</button><button className="bg-slate-700" onClick={()=>{setError('');load().catch(e=>setError(e.message));}}>Load comparisons</button></div>
    {error && <p role="alert" className="text-red-700">{error}</p>}{items.map(item=><div className="mt-2 rounded bg-slate-50 p-3 text-sm" key={item.id}><p className="font-semibold">{item.outcome.replaceAll('_', ' ')}</p><p>{item.explanation}</p><p>Observation: {item.observation_reference} · {item.evidence_status.replaceAll('_', ' ')}</p><p>{new Date(item.created_at).toLocaleString()}</p></div>)}
  </section>;
}
