import { useEffect, useRef, useState } from 'react'
import { clearToken, request, type Message, type Proposal, type Scenario, type Session, type ToolEvent } from './chat-api'

const YEAR = new Date().getFullYear()
const ICONS: Record<string, string> = {return:'↶',replacement:'⇄',refund:'◷',multi:'⊞',cancel:'⌁',exchange:'↗'}

function overlaps(events: ToolEvent[]) {
  return events.some((a,i) => a.started_at && a.ended_at && events.slice(i+1).some(b => b.started_at && b.ended_at &&
    Date.parse(a.started_at!) < Date.parse(b.ended_at) && Date.parse(b.started_at) < Date.parse(a.ended_at!)))
}
function Clock({value}: {value: string | null | undefined}) {
  return <>{value ? new Date(value).toLocaleTimeString('en-GB',{hour12:false}) : 'Unavailable'}</>
}
function Activity({messages,busy}: {messages: Message[];busy: boolean}) {
  const turns = messages.filter(m => m.role==='assistant')
  const [picked,setPicked] = useState('latest')
  const turn = picked==='latest' ? turns.at(-1) : turns.find(t=>t.message_id===picked) || turns.at(-1)
  const events = turn?.tool_events || []
  const batches = [...new Set(events.map(e=>e.batch))]
  return <section className="activity-panel" aria-label="Tool activity">
    <div className="activity-header"><span className="section-label">THE EXECUTION</span><h2>Tool activity <span>{events.length}</span></h2><p>Actual calls, arguments and observations.</p></div>
    <div className="activity-body">
      {!!turns.length && <label className="activity-select">Conversation turn<select aria-label="Activity turn" value={picked} onChange={e=>setPicked(e.target.value)}><option value="latest">Latest response</option>{turns.map((t,i)=><option key={t.message_id} value={t.message_id}>Response {i+1} · {t.tool_events?.length || 0} events</option>)}</select></label>}
      {busy && <div className="activity-pending" role="status">◌ Request in progress. Events appear after the response completes.</div>}
      {!events.length && !busy && <div className="activity-empty"><span>⌘</span><h3>{turn ? 'No tools needed' : 'Follow the agent’s work'}</h3><p>{turn ? 'This response did not use observable tools. Safety and blocked requests also bypass tool execution.' : 'Send a question to see the tools the agent selects, the information it checks and how each call completes.'}</p></div>}
      {batches.map(batch => {
        const calls=events.filter(e=>e.batch===batch)
        const mode=overlaps(calls) ? 'Overlapping calls' : calls.every(e=>e.execution==='managed') ? 'Managed retrieval' : 'Sequential calls'
        return <div className="activity-batch" key={batch}><div className="batch-label"><span>BATCH {batch}</span><small>{mode}</small></div>{calls.map((e,i)=><details className={`event-card ${e.status}`} key={e.id || `${batch}-${i}`} open={events.length<5}><summary><span className="event-indicator">{e.status==='error'?'!':e.status==='cached'?'↻':'✓'}</span><code>{e.name}</code><span className="event-duration">{e.duration_ms===null || e.duration_ms===undefined ? '—' : `${e.duration_ms.toFixed(1)} ms`}</span></summary><p>{e.summary}</p><div className="event-meta"><span>{e.status}</span><span>{e.executed===false ? 'Cache hit · no query' : e.execution}</span>{e.attempt>1 && <span>Retry {e.attempt-1}</span>}</div><div className="event-arguments"><span>ARGUMENTS</span><pre>{JSON.stringify(e.arguments || {},null,2)}</pre></div><div className="event-times"><span>Start <Clock value={e.started_at}/></span><span>End <Clock value={e.ended_at}/></span></div>{e.execution==='managed' && <p className="timing-note">Foundry exposes the retrieval event; execution timing is unavailable.</p>}</details>)}</div>
      })}
      {turn?.trace_id && <div className="trace-reference"><span>TRACE ID</span><code>{turn.trace_id}</code></div>}
    </div><div className="activity-footer">Observed execution only · No hidden reasoning</div>
  </section>
}

export default function App() {
  const [scenarios,setScenarios]=useState<Scenario[]>([])
  const [session,setSession]=useState<Session|null>(null)
  const [selected,setSelected]=useState('return_recent')
  const [messages,setMessages]=useState<Message[]>([])
  const [input,setInput]=useState('')
  const [busy,setBusy]=useState(false)
  const [loading,setLoading]=useState(true)
  const [error,setError]=useState('')
  const [privacy,setPrivacy]=useState(false)
  const end=useRef<HTMLDivElement>(null)
  const composer=useRef<HTMLTextAreaElement>(null)
  useEffect(()=>{
    let active=true
    async function init() {
      try {
        const list=await request<Scenario[]>('/scenarios')
        if (!active) return
        setScenarios(list)
        if (sessionStorage.getItem('hygge-session')) {
          try {const s=await request<Session>('/session');if(active){setSession(s);setSelected(s.scenario.scenario_key);setMessages(s.messages)}}
          catch {clearToken();if(active)setSelected(list[0]?.scenario_key || '')}
        } else setSelected(list[0]?.scenario_key || '')
      } catch(e){if(active)setError((e as Error).message)} finally{if(active)setLoading(false)}
    }
    void init();return()=>{active=false}
  },[])
  useEffect(()=>{if(messages.length)end.current?.scrollIntoView({behavior:'smooth',block:'nearest'})},[messages,busy])
  const scenario=scenarios.find(s=>s.scenario_key===selected) || session?.scenario
  const families=scenarios.filter((s,i,all)=>all.findIndex(v=>v.family===s.family)===i)
  const variants=scenarios.filter(s=>s.family===scenario?.family)
  async function start(key=selected) {
    const s=scenarios.find(x=>x.scenario_key===key)
    if(!s)return
    setBusy(true);setError('')
    try {const result=await request<Session>('/sessions',{demo_key:s.demo_key,scenario_key:key});setSession(result);setSelected(key);setMessages([]);setInput(s.example)}
    catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  async function send(text=input) {
    if(!text.trim() || busy || !session)return
    setError('');setInput('');setBusy(true)
    const user:Message={message_id:crypto.randomUUID(),role:'user',reply:text.trim()}
    setMessages(m=>[...m,user])
    try {const result=await request<Message>('/chat',{message:text.trim()});setMessages(m=>[...m,result])}
    catch(e){setError((e as Error).message);setInput(text);setMessages(m=>m.filter(x=>x.message_id!==user.message_id))}
    finally{setBusy(false);composer.current?.focus()}
  }
  async function act(p:Proposal,action:'confirm'|'cancel') {
    setBusy(true);setError('')
    try {const updated=await request<Proposal>(`/proposals/${p.id}/${action}`,{});setMessages(m=>m.map(x=>x.proposal?.id===p.id?{...x,proposal:updated}:x))}
    catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  return <div className="app-shell">
    <header className="site-header"><a className="wordmark" href="/" aria-label="Hygge Customer Support">hygge<span>customer support</span></a><div className="header-right"><span className="service-badge"><i/> Tool orchestration</span><button className="text-button" onClick={()=>setPrivacy(!privacy)} aria-expanded={privacy}>Privacy ↗</button></div></header>
    {privacy && <div className="privacy-note">Messages are sent to Microsoft Azure for safety checks and AI responses. Conversations are retained for 24 hours by default. Please do not enter real personal information. All operations use isolated session data.</div>}
    <main className="workspace orchestration-workspace">
      <aside className="scenario-panel"><div className="section-label">SIX WAYS TO EXPLORE <span>01 — 06</span></div><h1>A little help.<br/><em>A little hygge.</em></h1><p className="intro">One question. The right tools.<br/>A thoughtful next step.</p>
        <section className="scenario-section"><div className="step-title"><span>01</span><h2>Choose a question</h2></div><p>Explore how the agent adapts to the facts.</p><div className="scenario-cards">{families.map((s,i)=><button className={`scenario-card ${scenario?.family===s.family?'active':''}`} key={s.family} disabled={busy || loading} onClick={()=>void start(s.scenario_key)}><span className="scenario-number">{String(i+1).padStart(2,'0')}</span><span>{s.title}</span><b>{ICONS[s.family]}</b></button>)}</div>
          {scenario && <><label className="select-label" htmlFor="variant">Scenario variant</label><div className="select-wrap"><select id="variant" value={selected} disabled={busy} onChange={e=>void start(e.target.value)}>{variants.map(s=><option key={s.scenario_key} value={s.scenario_key}>{s.variant}</option>)}</select></div><div className="profile-line"><span>{scenario.display_name}</span><small>{scenario.demo_key}</small></div>{!session && <button className="start-button" disabled={busy || loading} onClick={()=>void start()}>Start conversation <span>↗</span></button>}</>}
        </section>
        <section className="orders-section"><div className="step-title"><span>02</span><h2>Your orders</h2><small>{(session?.scenario || scenario)?.orders.length || 0}</small></div>{(session?.scenario || scenario)?.orders.slice(0,3).map(o=><article className="order-card" key={o.id}><div className="order-top"><span>ORDER #{o.id}</span><span className={`order-status ${o.status==='delivered'?'delivered':''}`}>{o.status.replaceAll('_',' ')}</span></div><div className="order-product"><div className="order-symbol">{ICONS[scenario?.family || 'return']}</div><div><h3>{o.items[0]?.name}</h3><p>DKK {o.amount}</p></div></div></article>)}</section>
        {session && <button className="reset-button" disabled={busy} onClick={()=>void start()}>↻ <span>Reset conversation</span></button>}
      </aside>
      <section className="chat-panel" aria-label="Customer support chat"><div className="chat-header"><div className="agent-icon">h<span>✳</span></div><div><h2>Hygge Support <span>AI assistant</span></h2><p><i/>{session?`Chatting as ${session.scenario.display_name}`:'Ready when you are'}</p></div><span className="chat-header-mark">✳</span></div>
        <div className="chat-scroll" role="log" aria-live="polite" aria-relevant="additions"><div className="conversation-date">{session?`REFERENCE DATE · ${session.business_date}`:'A WARM WELCOME'}</div><div className="welcome-message"><div className="mini-avatar">h</div><div className="welcome-content"><span className="message-name">Hygge Support</span><div className="bubble"><p>Hi{session?` ${session.scenario.display_name.split(' ')[0]}`:' there'}! Welcome to Hygge Home. ☀</p><p>I can help investigate your orders, check product options and explain your next steps. What would you like to know?</p></div></div></div>
          {messages.length===0 && scenario && <div className="featured-question"><span className="section-label">TRY THIS QUESTION</span><p>{scenario.example}</p>{scenario.target_sku && <small>Target model: {scenario.target_sku}</small>}<button disabled={!session || busy} onClick={()=>void send(scenario.example)}>Ask this question ↗</button><small>You can edit the question below or ask something else.</small></div>}
          {messages.map(m=><div className={`chat-message ${m.role}`} key={m.message_id}>{m.role==='assistant' && <div className="mini-avatar">h</div>}<div className="message-body"><span className="message-name">{m.role==='user'?'You':'Hygge Support'}</span><div className="bubble"><p>{m.reply}</p></div>{!!m.citations?.length && <div className="citation-list">{m.citations.map(c=><span key={c.policy_id} title={c.title}>↗ {c.policy_id} · {c.title}</span>)}</div>}{!!m.tool_events?.length && <span className="message-caption">◈ {m.tool_events.length} observed tool events · details on the right</span>}{m.proposal && <div className="proposal"><span className="section-label">{m.proposal.type==='escalate'?'SUPPORT REVIEW':'YOUR NEXT STEP'}</span><h3>{m.proposal.type==='escalate'?'Support review':'Create a return request'}</h3>{m.proposal.order_id && <p>Order #{m.proposal.order_id} · Up to DKK {m.proposal.amount}</p>}<p className="action-note">No real refund or staff notification occurs.</p>{m.proposal.status==='pending_confirmation'?<div className="proposal-buttons"><button disabled={busy} onClick={()=>void act(m.proposal!,'confirm')}>Confirm request</button><button className="cancel" disabled={busy} onClick={()=>void act(m.proposal!,'cancel')}>Cancel</button></div>:<div className="proposal-result">{m.proposal.status==='executed'?'✓ Simulated request recorded':m.proposal.status==='expired'?'Request expired — please check eligibility again':'Request cancelled'}</div>}</div>}</div></div>)}
          {busy && session && <div className="thinking" role="status"><span/><span/><span/> Taking a thoughtful look…</div>}<div ref={end}/>
        </div><div className="composer-area">{error && <div className="error" role="alert">{error}</div>}<form onSubmit={e=>{e.preventDefault();void send()}}><textarea ref={composer} aria-label="Your message" placeholder={session?'Ask about your orders or products…':'Choose a question to start…'} value={input} onChange={e=>setInput(e.target.value)} maxLength={2000} disabled={!session || busy} rows={3} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();void send()}}}/><button type="submit" className="send-button" aria-label="Send message" disabled={!session || busy || !input.trim()}>↑</button></form><div className="composer-foot"><span>Tools are selected by the agent.</span><span>{input.length>1700?`${input.length}/2000`:'↵ to send · shift ↵ for a new line'}</span></div></div>
      </section><Activity messages={messages} busy={busy}/>
    </main><footer className="site-footer"><span>DESIGNED FOR A LITTLE PEACE OF MIND.</span><span><i/> Demo · No real transactions</span><span>Hygge Home © {YEAR}</span></footer>
  </div>
}
