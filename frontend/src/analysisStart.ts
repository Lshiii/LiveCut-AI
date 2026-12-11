import { analysisReadinessChecks, type ExecutorState } from './executors.ts'

type ReadinessCheck = ReturnType<typeof analysisReadinessChecks>[number]
export type AnalysisStartIssue = ReadinessCheck & { status: 'MISSING' | 'INVALID' }

export interface AnalysisStartReview {
  operation: 'create' | 'resume' | 'rough-cut' | 'resume-rough-cut'
  input: string
  issues: AnalysisStartIssue[]
  usesAsr: boolean
}

export function analysisStartIssues(state: ExecutorState, useOcr: boolean, reuseAsr: boolean): AnalysisStartIssue[] {
  return analysisReadinessChecks(state, useOcr, reuseAsr)
    .filter((check): check is AnalysisStartIssue => check.status === 'MISSING' || check.status === 'INVALID')
}
