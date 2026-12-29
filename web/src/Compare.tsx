import { useEffect, useRef, useState } from "react"
import { ArrowUpRight, Columns2 } from "lucide-react"
import { Failure, message, request, type Corpus, type Detail, type Hit } from "./api"
import { Reader } from "./Reader"

const methods = {
  fts: "FTS", bm25: "BM25", tfidf: "TF-IDF", hybrid: "TF-IDF + BM25",
  dense: "Semantic", dense_hybrid: "Semantic + BM25",
}
type Method = keyof typeof methods
type Item = Pick<Hit, "document_id" | "version_id" | "excerpt" | "literal"> & {name:string; rank:number}
type Window = { method: Method; status: string; elapsed_ms: number; hits: Item[] }
type Pair = { windows: [Window, Window]; comparable: boolean }
const reasons:Record<string,string> = {
  stale:"Index out of date. Refresh and publish a current version.",
  unbuilt:"Index unpublished. Ask the operator to publish it.",
  model_disabled:"Model not configured.", model_capability:"Required model capability missing.",
  model_missing:"Model not installed.",model_offline:"Model service unavailable or timed out.",
  model_memory:"Insufficient memory.",busy:"Vector service busy.",limit:"Processing limit reached.",
  model_timeout:"Model response timed out.", timeout:"Request timed out."
}
const id = (h:Item) => h.document_id + "/" + h.version_id

export function Compare({ corpus,token,expire }:{corpus:Corpus;token:string;expire:()=>void}) {
  const [query,setQuery]=useState("")
  const [choice,choose]=useState<Method[]>(["fts","tfidf"])
  const [pair,setPair]=useState<Pair>()
  const [active,select]=useState(0)
  const [filter,filterBy]=useState("all")
  const [semantic,enable]=useState(false)
  const [detail,show]=useState<Detail>()
  const [error,report]=useState("")
  const [busy,working]=useState(false)
  const current=useRef<AbortController | undefined>(undefined)
  function clear(){
    current.current?.abort()
    current.current=undefined
    setPair(undefined); show(undefined); working(false); report(""); filterBy("all")
  }
  function failed(e:unknown){
    clear()
    if(e instanceof Failure && e.status===401) return expire()
    report(e instanceof Failure && e.status===409 ? "The library changed. Run a fresh comparison." :
      e instanceof Error && e.name==="TimeoutError" ? "Timed out. No automatic retry." : message(e))
  }
  useEffect(()=>{
    const session=new AbortController()
    request<{semantic:boolean}>("corpora/"+corpus.id+"/passages",token,undefined,undefined,session.signal)
      .then(data=>{ if(!session.signal.aborted) enable(data.semantic) })
      .catch(e=>{ if(!session.signal.aborted) failed(e) })
    return ()=>{session.abort();current.current?.abort()}
  },[token,corpus.id])
  async function submit(item?:Item){
    if(current.current)return
    if(!item)clear()
    const attempt=new AbortController()
    current.current=attempt
    working(true)
    try{
      if(item){
        const data=await request<Detail>("documents/"+item.document_id+"?corpus="+corpus.id,token,undefined,undefined,attempt.signal)
        const l=item.literal
        if(data.document_id!==item.document_id || data.version_id!==item.version_id ||
          (l && (l.start<0 || l.start>=l.end || l.end>Array.from(data.body).length ||
           Array.from(data.body).slice(l.start,l.end).join("")!==Array.from(item.excerpt).slice(l.offset,l.offset+l.end-l.start).join("") ||
           (l.page!==null && !data.file?.positions.some(p=>p.unit==="page" && p.number===l.page && p.start<=l.start && p.end>=l.end)))))
          throw new Failure(409)
        if(!attempt.signal.aborted) show({...data,literal:l})
      }else{
        const result=await request<Pair>("compare",token,{corpus:corpus.id,query:query.trim(),left:choice[0],right:choice[1],top_k:8},undefined,attempt.signal,245000)
        if(result.windows.length!==2 || result.windows.some((w,i)=>w.method!==choice[i]) ||
          result.comparable!==result.windows.every(w=>w.status==="ready"))throw new Failure(409)
        const versions=new Map<string,string>()
        for(const w of result.windows){
          if(w.hits.length>8 || w.status!=="ready" && w.hits.length)throw new Failure(409)
          const documents=new Set<string>()
          for(const [index,h] of w.hits.entries()){
            if(h.rank!==index+1 || documents.has(h.document_id) ||
              versions.has(h.document_id) && versions.get(h.document_id)!==h.version_id)
              throw new Failure(409)
            documents.add(h.document_id)
            versions.set(h.document_id,h.version_id)
          }
        }
        if(!attempt.signal.aborted){setPair(result);select(0)}
      }
    }catch(e){if(!attempt.signal.aborted)failed(e)}
    finally{if(current.current===attempt){current.current=undefined;working(false)}}
  }
  const both=pair?.windows[0].hits.filter(h=>pair.windows[1].hits.some(other=>id(h)===id(other))).length??0
  return <section className="workspace comparison" aria-busy={busy}>
    <div className="heading"><div><span className="label"><Columns2/> Compare retrieval</span>
      <h1>{corpus.name}</h1><p>Same library, same question, up to eight documents per method.</p></div></div>
    <form className="question-card" onSubmit={e=>{e.preventDefault();void submit()}}>
      <textarea disabled={busy} aria-label="Comparison question" rows={2} maxLength={512} value={query}
        onChange={e=>{clear();setQuery(e.target.value)}} placeholder="Search for a topic or phrase…"
        onKeyDown={e=>{if((e.ctrlKey||e.metaKey)&&e.key==="Enter"){e.preventDefault();e.currentTarget.form?.requestSubmit()}}}/>
      <div className="compare-controls">{choice.map((m,i)=><label key={i}>{i?"Right":"Left"} method
        <select value={m} disabled={busy} onChange={e=>{clear();choose(choice.map((x,j)=>i===j?e.target.value as Method:x))}}>
          {Object.entries(methods).map(([k,name])=><option key={k} value={k} disabled={k.startsWith("dense")&&!semantic}>{name}</option>)}
        </select></label>)}
        <button className="primary" disabled={busy || !query.trim() || choice[0]===choice[1] || !corpus.documents}>Compare results</button></div>
    </form>
    <p className="rag-help">Compare ranks, not scores. Search shows each document once. Answers may cite multiple pages.
      {choice.some(m=>m.startsWith("dense")) && " Semantic retrieval sends authorized passages to the configured local service."}</p>
    {busy && <button onClick={()=>{clear();report("Stopped waiting. An admitted request may still finish.")}}>Cancel comparison</button>}
    {error && <p role="alert">{error}</p>}
    {pair && <section aria-live="polite">
      {pair.comparable?<div className="rank-filters">{["All results","Shared · "+both,
        "Left only · "+(pair.windows[0].hits.length-both),"Right only · "+(pair.windows[1].hits.length-both)].map((t,i)=>{
        const key=["all","shared","left","right"][i]
        return <button key={key} aria-pressed={filter===key} onClick={()=>{filterBy(key);if(i>1)select(i-2)}}>{t}</button>
      })}</div>:<p className="coverage">One or both methods are unavailable. Comparison metrics are hidden.</p>}
      <div className="rank-switch">{choice.map((m,i)=><button key={m} aria-pressed={active===i} onClick={()=>select(i)}>{methods[m]}</button>)}</div>
      <div className="rank-columns">{pair.windows.map((w,i)=>{
        const visible=w.hits.map(h=>({h,other:pair.windows[1-i].hits.find(o=>id(o)===id(h))}))
          .filter(({other})=>filter==="all" || (other?filter==="shared":filter===(i?"right":"left")))
        return <section key={w.method} data-active={active===i} aria-label={methods[w.method]+" ranking"}>
          <h2>{methods[w.method]} <small>{w.elapsed_ms.toFixed(1)} ms</small></h2>
          {w.status!=="ready"?<p className="coverage">{reasons[w.status]??"Method unavailable."}</p>:
            !visible.length?<p className="rag-help">No matching documents in this view.</p>:
            visible.map(({h,other})=><button className="rank-item" key={id(h)} onClick={()=>submit(h)} disabled={busy}>
              <strong>#{h.rank}　{h.name}<ArrowUpRight/></strong><span>{h.excerpt}</span>
              <small>{h.literal?.page?"Page "+h.literal.page+" · ":""}Version {h.version_id.slice(0,8)}
              {pair.comparable && (other?" · "+(other.rank===h.rank?"Same rank":Math.abs(other.rank-h.rank)+(h.rank<other.rank?" higher":" lower")):i?" · Right only":" · Left only")}</small>
            </button>)}
        </section>
      })}</div>
    </section>}
    {detail&&<Reader doc={detail} token={token} corpus={corpus.id} failed={failed} close={()=>show(undefined)}/>}
  </section>
}
