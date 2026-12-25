/**
 * Global Agent V0 wire types. Mirrors backend/services/agent_context_service.py.
 *
 * Two shapes, and the difference between them is the point:
 *
 * - `AgentContextDigest` is recorded ON each answer: what the agent could see
 *   when THAT answer was produced. The space changes over time, so recomputing
 *   it later would describe today's space as if it were that turn's — hence
 *   stored, not derived.
 * - `AgentContextInspector` is recomputed live for the Context Inspector and
 *   carries the literal prompt block, so "it really uses the space" can be
 *   checked by eye instead of taken on trust.
 */

export interface AgentContextSource {
  id: string
  title: string
  kind: string
  /** Characters of block text in this source (not bytes, not JSON). */
  chars: number
  /** Whether its text actually went into the prompt this turn. */
  excerpted: boolean
}

export interface AgentContextConversation {
  id: string
  title: string
}

/** One thing this space remembers from a conversation that already ended. */
export interface AgentContextMemory {
  id: string
  text: string
  /** Title of the conversation it came from; null if that chat was deleted. */
  fromConversation: string | null
}

export interface AgentContextSeria {
  initialized: boolean
  revision: number
  activeChunk?: {
    id: string
    title: string
    hasCheckpoint: boolean
  } | null
  pausedCount?: number
  detourStack?: string[]
  readyFrontier?: { id: string; title: string; status: string }[]
  needsExpansion?: boolean
  truncated?: boolean
}

export interface AgentContextSeriaEvent {
  kind: 'detour_pushed' | 'proposal_created' | 'no_op' | string
  autonomyLevel: 'L0' | 'L2' | 'L3' | string
  reason: string
  revision?: number | null
  targetChunkId?: string | null
  detourChunkIds?: string[]
  proposalId?: string | null
  evidenceRefs?: string[]
}

export interface AgentContextDigest {
  space: { id: string; name: string }
  sources: AgentContextSource[]
  conversations: AgentContextConversation[]
  /**
   * The memories that were IN THE PROMPT for this turn — frozen when the turn
   * started, exactly like the prompt itself.
   */
  memories: AgentContextMemory[]
  /** The space's real total, which can exceed `memories` (the prompt caps it). */
  memoriesTotal: number
  /**
   * Memories written DURING this turn. Disjoint from `memories` by
   * construction: something written now cannot have been in its own prompt, so
   * merging the two lists would claim the model saw what it had just produced.
   */
  memoriesWritten: { id: string; text: string; created: boolean }[]
  /** Seria slice handed into the prompt at the start of this turn (P1/P2). */
  seria?: AgentContextSeria
  /** Seria reactions/proposals produced DURING this turn (disjoint from `seria`). */
  seriaEvents?: AgentContextSeriaEvent[]
  /** How many earlier messages of THIS conversation were replayed. */
  historyMessages: number
  promptChars: number
  excerptChars: number
  /** What the turn did: "answer", or the tool type that attached a card. */
  action: string
}

export interface AgentContextExcerpt {
  sourceId: string
  title: string
  chars: number
  truncated: boolean
  text: string
}

export interface AgentContextInspector extends AgentContextDigest {
  /** The exact text handed to the model as $space_context. */
  promptBlock: string
  excerpts: AgentContextExcerpt[]
  budget: {
    excerptTotalChars: number
    excerptPerSourceChars: number
    sourceListCap: number
  }
}