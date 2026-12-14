/**
 * The guest's chat kept in the browser (SPEC §5.7): the `conversation_id` and the messages on
 * screen, per hotel, in localStorage, so a page refresh continues the same conversation.
 * SPEC §8 has no "get transcript" route for guests, so the screen copy lives here.
 */
import type { ChatResponse } from '@/api'

export interface ChatItem {
  id: string
  role: 'guest' | 'agent'
  text: string
  /** Guest messages: the id sent to the API; a retry reuses it (SPEC §5.8, AC-15). */
  client_message_id?: string
  status?: 'sending' | 'failed'
  error?: string
  response?: ChatResponse
}

export interface StoredChat {
  conversation_id: string | null
  items: ChatItem[]
}

const key = (slug: string) => `hotelflow-chat:${slug}`

export function loadChat(slug: string): StoredChat {
  try {
    const raw = localStorage.getItem(key(slug))
    if (raw) {
      const c = JSON.parse(raw) as StoredChat
      // A message still "sending" when the page closed is shown as failed, so it can be retried.
      return { ...c, items: c.items.map((i) => (i.status === 'sending' ? { ...i, status: 'failed', error: 'Not sent' } : i)) }
    }
  } catch {
    // ignore broken storage
  }
  return { conversation_id: null, items: [] }
}

export function saveChat(slug: string, chat: StoredChat): void {
  localStorage.setItem(key(slug), JSON.stringify(chat))
}

export function clearChat(slug: string): void {
  localStorage.removeItem(key(slug))
}
