/**
 * React Query data hooks and mutations for the Seria P1/P2 REST API.
 *
 * Every mutating endpoint returns the authoritative `snapshot` from Postgres,
 * so we write it straight into the React Query cache (`setQueryData`) for zero
 * stale-revision flicker between consecutive user clicks.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiClient } from '@/lib/apiClient'
import { retryUnlessClientError, signOutOn401 } from '@/lib/apiUtils'
import type {
  SeriaCanvasProjection,
  SeriaCheckpoint,
  SeriaCreateTrackInput,
  SeriaGridProjection,
  SeriaInitInput,
  SeriaPatchResult,
  SeriaProposal,
  SeriaReplanCheckResult,
  SeriaSnapshot,
} from './types'

export const seriaQueryKey = (projectId: string) => ['seria', projectId] as const
export const seriaProjectionQueryKey = (
  projectId: string,
  mode: 'grid' | 'canvas' | 'wandering'
) => ['seria', projectId, 'projection', mode] as const

async function fetchSeria(projectId: string): Promise<SeriaSnapshot> {
  const { data } = await signOutOn401(
    apiClient.get<SeriaSnapshot>(`/api/v1/projects/${projectId}/seria`)
  )
  return data
}

export function useSeriaQuery(projectId: string | undefined) {
  return useQuery({
    queryKey: seriaQueryKey(projectId ?? 'none'),
    queryFn: () => fetchSeria(projectId as string),
    enabled: Boolean(projectId),
    retry: retryUnlessClientError,
    staleTime: 15_000,
    throwOnError: false,
  })
}

function useApplySnapshotCache(projectId: string) {
  const queryClient = useQueryClient()
  return (result: SeriaPatchResult) => {
    queryClient.setQueryData(seriaQueryKey(projectId), result.snapshot)
    void queryClient.invalidateQueries({
      queryKey: ['seria', projectId, 'projection'],
    })
  }
}

export function useInitSeriaMutation(projectId: string) {
  const sync = useApplySnapshotCache(projectId)
  return useMutation({
    mutationFn: async (input: SeriaInitInput) => {
      const { data } = await signOutOn401(
        apiClient.post<SeriaPatchResult>(`/api/v1/projects/${projectId}/seria/init`, {
          mode: input.mode,
          goalSummary: input.goalSummary ?? null,
          startingPoint: input.startingPoint ?? null,
          planNotes: input.planNotes ?? null,
        })
      )
      return data
    },
    onSuccess: sync,
  })
}

export function useExpandSeriaMutation(projectId: string) {
  const sync = useApplySnapshotCache(projectId)
  return useMutation({
    mutationFn: async (milestoneId?: string | null) => {
      const { data } = await signOutOn401(
        apiClient.post<SeriaPatchResult>(
          `/api/v1/projects/${projectId}/seria/expand`,
          { milestoneId: milestoneId ?? null }
        )
      )
      return data
    },
    onSuccess: sync,
  })
}

export function useActivateChunkMutation(projectId: string) {
  const sync = useApplySnapshotCache(projectId)
  return useMutation({
    mutationFn: async (params: {
      chunkId: string
      expectedRevision: number
      threadId?: string | null
    }) => {
      const { data } = await signOutOn401(
        apiClient.post<SeriaPatchResult>(
          `/api/v1/projects/${projectId}/seria/chunks/${params.chunkId}/activate`,
          {
            expectedRevision: params.expectedRevision,
            threadId: params.threadId ?? null,
          }
        )
      )
      return data
    },
    onSuccess: sync,
  })
}

export function useCheckpointChunkMutation(projectId: string) {
  const sync = useApplySnapshotCache(projectId)
  return useMutation({
    mutationFn: async (params: {
      chunkId: string
      expectedRevision: number
      checkpoint: SeriaCheckpoint
      pause?: boolean
    }) => {
      const { data } = await signOutOn401(
        apiClient.post<SeriaPatchResult>(
          `/api/v1/projects/${projectId}/seria/chunks/${params.chunkId}/checkpoint`,
          {
            expectedRevision: params.expectedRevision,
            checkpoint: params.checkpoint,
            pause: params.pause ?? true,
          }
        )
      )
      return data
    },
    onSuccess: sync,
  })
}

export function useSeriaPatchesMutation(projectId: string) {
  const sync = useApplySnapshotCache(projectId)
  return useMutation({
    mutationFn: async (params: {
      expectedRevision: number
      patches: Record<string, unknown>[]
      reason?: string
      triggerKind?: 'init' | 'manual' | 'transition'
    }) => {
      const { data } = await signOutOn401(
        apiClient.post<SeriaPatchResult>(
          `/api/v1/projects/${projectId}/seria/patches`,
          {
            expectedRevision: params.expectedRevision,
            patches: params.patches,
            reason: params.reason ?? '',
            triggerKind: params.triggerKind ?? 'manual',
          }
        )
      )
      return data
    },
    onSuccess: sync,
  })
}

export interface SeriaResolveProposalResult {
  proposal: SeriaProposal
  applied: boolean
  revision: number
  snapshot: SeriaSnapshot
}

export function useResolveProposalMutation(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: {
      proposalId: string
      decision: 'accept' | 'reject'
      note?: string | null
    }) => {
      const { data } = await signOutOn401(
        apiClient.post<SeriaResolveProposalResult>(
          `/api/v1/projects/${projectId}/seria/proposals/${params.proposalId}/resolve`,
          {
            decision: params.decision,
            note: params.note ?? null,
          }
        )
      )
      return data
    },
    onSuccess: (result) => {
      queryClient.setQueryData(seriaQueryKey(projectId), result.snapshot)
      void queryClient.invalidateQueries({
        queryKey: ['seria', projectId, 'projection'],
      })
    },
  })
}

export function useUndoRevisionMutation(projectId: string) {
  const sync = useApplySnapshotCache(projectId)
  return useMutation({
    mutationFn: async (params: { revision: number; reason?: string }) => {
      const { data } = await signOutOn401(
        apiClient.post<SeriaPatchResult>(
          `/api/v1/projects/${projectId}/seria/revisions/${params.revision}/undo`,
          { reason: params.reason ?? 'user_undo' }
        )
      )
      return data
    },
    onSuccess: sync,
  })
}

export function useSeriaGridProjectionQuery(projectId: string | undefined) {
  return useQuery({
    queryKey: seriaProjectionQueryKey(projectId ?? 'none', 'grid'),
    queryFn: async () => {
      const { data } = await signOutOn401(
        apiClient.get<SeriaGridProjection>(
          `/api/v1/projects/${projectId}/seria/projections`,
          { params: { mode: 'grid' } }
        )
      )
      return data
    },
    enabled: Boolean(projectId),
    retry: retryUnlessClientError,
    staleTime: 15_000,
    throwOnError: false,
  })
}

export function useSeriaCanvasProjectionQuery(projectId: string | undefined) {
  return useQuery({
    queryKey: seriaProjectionQueryKey(projectId ?? 'none', 'canvas'),
    queryFn: async () => {
      const { data } = await signOutOn401(
        apiClient.get<SeriaCanvasProjection>(
          `/api/v1/projects/${projectId}/seria/projections`,
          { params: { mode: 'canvas' } }
        )
      )
      return data
    },
    enabled: Boolean(projectId),
    retry: retryUnlessClientError,
    staleTime: 15_000,
    throwOnError: false,
  })
}

export function useCreateTrackMutation(projectId: string) {
  const sync = useApplySnapshotCache(projectId)
  return useMutation({
    mutationFn: async (input: SeriaCreateTrackInput) => {
      const { data } = await signOutOn401(
        apiClient.post<SeriaPatchResult>(
          `/api/v1/projects/${projectId}/seria/tracks`,
          {
            kind: input.kind,
            title: input.title,
            priority: input.priority ?? 'normal',
          }
        )
      )
      return data
    },
    onSuccess: sync,
  })
}

export function useReplanCheckMutation(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params?: { dryRun?: boolean; ignoreGrace?: boolean }) => {
      const { data } = await signOutOn401(
        apiClient.post<SeriaReplanCheckResult>(
          `/api/v1/projects/${projectId}/seria/replan/check`,
          {
            dryRun: params?.dryRun ?? false,
            ignoreGrace: params?.ignoreGrace ?? false,
          }
        )
      )
      return data
    },
    onSuccess: (result) => {
      queryClient.setQueryData(seriaQueryKey(projectId), result.snapshot)
      void queryClient.invalidateQueries({
        queryKey: ['seria', projectId, 'projection'],
      })
    },
  })
}
