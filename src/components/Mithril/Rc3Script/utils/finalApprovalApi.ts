/** #1105: the page's calls to the final-approval proxies. The server decides; a refusal's message comes back as `error`. */
import type { FinalApprovalChange } from './finalApproval';

export interface FinalApprovalCallResult {
  success: boolean;
  error?: string;
  code?: string;
  changes?: FinalApprovalChange[];
}

async function post(url: string, body: Record<string, unknown>): Promise<FinalApprovalCallResult> {
  try {
    const response = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok) {
      return {
        success: false,
        error: data.error || 'Failed',
        code: data.code,
        changes: Array.isArray(data.changes) ? data.changes : undefined,
      };
    }
    return { success: true };
  } catch (error) {
    return { success: false, error: error instanceof Error ? error.message : 'Unknown error' };
  }
}

export function approveFinalCut(input: {
  projectId: string;
  cutJobId: string;
  approverName?: string;
  reason?: string;
}) {
  return post('/api/rc3-approvals/final', input);
}

export function withdrawFinalApproval(input: { projectId: string; partIndex: number }) {
  return post('/api/rc3-approvals/final/withdraw', input);
}
