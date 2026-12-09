export type Order = { id: string; status: string; amount: string; currency: string; delivered_at: string | null; items: {sku: string; name: string; quantity: number}[] }
export type Scenario = { scenario_key: string; family: string; title: string; variant: string; demo_key: string; display_name: string; description: string; orders: Order[]; examples: string[]; example: string; target_sku: string | null }
export type Proposal = { id: string; type: string; status: string; order_id?: string; amount?: string; currency?: string; result?: string }
export type ToolEvent = { id: string; name: string; arguments: Record<string, unknown>; status: string; summary: string; batch: number; attempt: number; execution: string; started_at: string | null; ended_at: string | null; observed_at?: string; duration_ms: number | null; executed: boolean }
export type Message = { message_id: string; role: 'user' | 'assistant'; reply: string; status?: string; trace_id?: string; citations?: {policy_id: string; title: string}[]; tool_events?: ToolEvent[]; proposal?: Proposal | null }
export type Session = { session_id: string; scenario: Scenario; messages: Message[]; business_date: string; token?: string }
const API_ORIGIN = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '')
let token = sessionStorage.getItem('hygge-session') || ''
export function clearToken() { token = ''; sessionStorage.removeItem('hygge-session') }
export async function request<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(API_ORIGIN + '/api' + path, { method: body === undefined ? 'GET' : 'POST', headers: { 'Content-Type': 'application/json', ...(token ? {Authorization: `Bearer ${token}`} : {}) }, ...(body === undefined ? {} : {body: JSON.stringify(body)}) })
  const data = await res.json()
  if (!res.ok) throw new Error(data.error?.message || 'Something went wrong. Please try again.')
  if (data.token) { token = data.token; sessionStorage.setItem('hygge-session', token) }
  return data
}
