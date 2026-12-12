import {useEffect, useState} from 'react';
type Item={id:string;issue_id:string;message:string;read_at:string|null;created_at:string};
export function Notifications({request}:{request:(path:string,init?:RequestInit)=>Promise<any>}) {
  const [items,setItems]=useState<Item[]>([]);const [error,setError]=useState('');
  async function load(){setItems(await request('/notifications'));}
  useEffect(()=>{load().catch(e=>setError(e.message));},[]);
  return <div className="mt-6"><h2 className="font-semibold">Notifications</h2><button className="mt-2 bg-slate-700" onClick={()=>load().catch(e=>setError(e.message))}>Refresh</button>{items.map(n=><div className="mt-2 rounded bg-slate-100 p-2 text-sm" key={n.id}><p>{n.message}</p><p className="text-xs">Issue {n.issue_id.slice(0,8)} · {n.read_at ? 'Read' : 'Unread'}</p>{!n.read_at && <button className="mt-1 bg-slate-700" onClick={()=>request(`/notifications/${n.id}/read`,{method:'POST'}).then(load).catch(e=>setError(e.message))}>Mark read</button>}</div>)}{error && <p role="alert" className="text-red-700">{error}</p>}</div>;
}
